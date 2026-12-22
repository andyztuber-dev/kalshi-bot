"""Compact 15m self-attention encoder, exported to NumPy for cheap inference.
No Torch is imported by the live worker. All tokens precede the forecast.
"""
import numpy as np

def logits(weights,x):
    w={k:np.asarray(v) for k,v in weights.items()}
    def linear(x,n):
        return x@w[n+".weight"].T+w[n+".bias"]
    def norm(x,n):
        return (x-x.mean(axis=-1,keepdims=True))/np.sqrt(x.var(axis=-1,keepdims=True)+1e-5)*w[n+".weight"]+w[n+".bias"]
    z=linear(x,"embed")
    # Encoder only sees closed quarters, including the last pre-opening candle.
    q,k,v=(linear(z,i) for i in ("q","k","v"))
    a=q@np.swapaxes(k,-1,-2)/np.sqrt(q.shape[-1])
    a=np.exp(a-a.max(axis=-1,keepdims=True));a/=a.sum(axis=-1,keepdims=True)
    h=norm(z+linear(a@v,"proj"),"n1")
    h=norm(h+linear(np.maximum(linear(h,"ff1"),0),"ff2"),"n2")
    return linear(h[...,-1,:],"out")[...,0]

def predict(model,x):
    z=float(logits(model["weights"],x))*model["cal_coef"]+model["cal_intercept"]
    return float(1/(1+np.exp(-np.clip(z,-30,30))))

def network():
    from torch import nn
    import torch
    class Encoder(nn.Module):
        def __init__(self):
            super().__init__()
            self.embed=nn.Linear(4,8)
            self.q=nn.Linear(8,8);self.k=nn.Linear(8,8);self.v=nn.Linear(8,8)
            self.proj=nn.Linear(8,8)
            self.n1=nn.LayerNorm(8);self.n2=nn.LayerNorm(8)
            self.ff1=nn.Linear(8,16);self.ff2=nn.Linear(16,8)
            self.out=nn.Linear(8,1)
        def forward(self,x):
            z=self.embed(x)
            a=torch.softmax(self.q(z)@self.k(z).transpose(-1,-2)/8**.5,dim=-1)
            h=self.n1(z+self.proj(a@self.v(z)))
            h=self.n2(h+self.ff2(torch.relu(self.ff1(h))))
            return self.out(h[:,-1]).flatten()
    return Encoder()

def fit(train_x,train_y,cal_x,cal_y,epochs=7,balanced=False):
    import torch
    from sklearn.linear_model import LogisticRegression
    torch.set_num_threads(1);torch.manual_seed(54)
    net=network();optimizer=torch.optim.AdamW(net.parameters(),lr=.002,weight_decay=.02)
    x=torch.tensor(np.asarray(train_x),dtype=torch.float32);y=torch.tensor(np.asarray(train_y),dtype=torch.float32)
    pos_weight=(len(y)-y.sum())/y.sum().clamp_min(1) if balanced else None
    for _ in range(epochs):
        for ids in torch.randperm(len(x)).split(128):
            optimizer.zero_grad()
            loss=torch.nn.functional.binary_cross_entropy_with_logits(net(x[ids]),y[ids],pos_weight=pos_weight)
            loss.backward();optimizer.step()
    net.eval()
    weights={k:v.detach().numpy().tolist() for k,v in net.state_dict().items()}
    z=logits(weights,np.asarray(cal_x))
    m=LogisticRegression(C=1,class_weight="balanced" if balanced else None).fit(z[:,None],cal_y)
    return dict(weights=weights,cal_coef=float(m.coef_[0,0]),cal_intercept=float(m.intercept_[0]))
