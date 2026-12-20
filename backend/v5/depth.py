"""Small DeepLOB variant for Coinbase L2. Its output never changes the primary race."""
from datetime import datetime
import numpy as np
from . import BOOK_TARGET

LENGTH = 32


def parse(payload,received):
    book = payload["pricebook"]
    if book["product_id"]!="BTC-USD":
        raise ValueError("wrong product")
    stamp = datetime.fromisoformat(book["time"].replace("Z","+00:00")).timestamp()
    if not 0 <= received-stamp <= 8:
        raise ValueError("book out of date")
    values = []
    ask_prev,bid_prev = 0.,float("inf")
    for ask,bid in zip(book["asks"][:10], book["bids"][:10]):
        a,b = float(ask["price"]),float(bid["price"])
        if not (0<b<a and a>ask_prev and b<bid_prev):
            raise ValueError("invalid depth")
        values.extend([a,float(ask["size"]),b,float(bid["size"])])
        ask_prev,bid_prev = a,b
    x = np.asarray(values)
    if len(x)!=40 or not np.isfinite(x).all() or np.min(x)<=0:
        raise ValueError("incomplete order book")
    return stamp,received,x


def sequence(samples,start):
    rows = [(t,x) for t,recv,x in samples if start-210<=t<=recv<start][-LENGTH:]
    if len(rows)!=LENGTH or start-rows[-1][0]>12:
        return None
    gaps = np.diff([t for t,_ in rows])
    if gaps.min()<=0 or gaps.max()>15:
        return None
    x = np.stack([r[1] for r in rows])
    mid = (x[-1,0]+x[-1,2])/2
    x[:,::2] = ((x[:,::2]/mid-1)*10000).clip(-100,100)
    x[:,1::2] = np.log1p(x[:,1::2])
    return x.astype('<f4').tobytes()


def network():
    import torch
    from torch import nn

    class DeepLOB(nn.Module):
        def __init__(self):
            super().__init__()
            def block(channels,width):
                return nn.Sequential(
                    nn.Conv2d(channels,8,(1,width),stride=(1,width)),nn.LeakyReLU(.01),
                    nn.Conv2d(8,8,(3,1),padding=(1,0)),nn.LeakyReLU(.01),
                    nn.Conv2d(8,8,(3,1),padding=(1,0)),nn.LeakyReLU(.01))
            self.spatial = nn.Sequential(block(1,2),block(8,2),block(8,10))
            self.paths = nn.ModuleList([
                nn.Sequential(nn.Conv1d(8,8,1),nn.ReLU(),nn.Conv1d(8,8,k,padding=k//2),nn.ReLU())
                for k in (3,5)] + [nn.Sequential(nn.MaxPool1d(3,1,1),nn.Conv1d(8,8,1),nn.ReLU())])
            self.temporal = nn.LSTM(24,16,batch_first=True)
            self.out = nn.Linear(16,1)

        def forward(self,x):
            z = self.spatial(x.unsqueeze(1)).squeeze(-1)
            z = torch.cat([part(z) for part in self.paths],1).transpose(1,2)
            return self.out(self.temporal(z)[0][:,-1]).flatten()
    return DeepLOB()


def decode(blob):
    return np.frombuffer(blob,dtype="<f4").reshape(LENGTH,40)


def fit(records, metadata=None):
    if len(records)<BOOK_TARGET:
        return None
    import torch
    torch.set_num_threads(1)
    torch.manual_seed(14)
    x = torch.from_numpy(np.stack([decode(blob) for blob,_ in records]))
    y = torch.tensor([int(up) for _,up in records],dtype=torch.float32)
    split = int(.8*len(y))
    # Exclude the adjacent label and any outcome published after validation began.
    train_ids=list(range(max(0,split-1)))
    if metadata is not None:
        start=metadata[split][0]
        train_ids=[i for i in train_ids if metadata[i][0]+900<start and metadata[i][1]<start]
    ids=torch.tensor(train_ids,dtype=torch.long)
    if len(ids)<500 or y[ids].unique().numel()<2:
        return None
    model = network()
    optimizer = torch.optim.Adam(model.parameters(),lr=.002)
    loss = torch.nn.BCEWithLogitsLoss()
    for _ in range(5):
        for batch in ids[torch.randperm(len(ids))].split(64):
            optimizer.zero_grad()
            error = loss(model(x[batch]),y[batch])
            error.backward()
            optimizer.step()
    model.eval()
    with torch.no_grad():
        pred = torch.sigmoid(model(x[split:]))
        brier = float(((pred-y[split:])**2).mean())
        base = float(((y[ids].mean()-y[split:])**2).mean())
    # Independent candidate must beat neutral, prevalence, and V5 on this same test.
    v5_brier=None
    if metadata is not None:
        prior=torch.tensor([m[2] for m in metadata[split:]],dtype=torch.float32)
        v5_brier=float(((prior-y[split:])**2).mean())
    limit=min(base,.25,v5_brier if v5_brier is not None else .25)
    return dict(model=model if brier<limit else None,brier=brier,n=len(records)-split,
                neutral=base,v5_brier=v5_brier,hits=int(((pred>=.5)==y[split:]).sum()))


def predict(model,blob):
    import torch
    with torch.no_grad():
        return float(torch.sigmoid(model(torch.tensor(decode(blob))[None,:]))[0])
