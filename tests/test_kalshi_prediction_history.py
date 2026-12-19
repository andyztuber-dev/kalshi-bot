"""Verify local SQL history and official-result reconciliation without network."""
import time
import unittest
from unittest.mock import AsyncMock, patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.api import btc_routes as routes

class HistoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_saved_once_and_official_settlement_only(self):
        engine = create_engine("sqlite://")
        sessions = sessionmaker(bind=engine)
        with patch.object(routes, "engine", engine), patch.object(routes, "SessionLocal", sessions):
            now = time.time()
            self.assertIsNone(routes._kalshi_saved("TEST"))
            response = {"ticker":"TEST", "prediction":{"up":70,"down":30}, "reference_price":99000}
            self.assertEqual(routes._kalshi_save(response, now-120), response)
            self.assertEqual(routes._kalshi_save(dict(response, prediction={"up":1,"down":99}), now-120), response)
            self.assertEqual(routes._kalshi_saved("TEST"), response)
            confirm = AsyncMock(return_value=None)
            with patch("backend.btcmarket.hybrid_model.fetch_official_result", confirm):
                history = await routes.kalshi_prediction_history()
            self.assertEqual(history["pending"],1)
            self.assertEqual(history["correct"],0)
            with sessions() as db:
                db.execute(routes._kalshi_log.update().values(last_checked=0))
                db.commit()
            with patch("backend.btcmarket.hybrid_model.fetch_official_result", AsyncMock(return_value="no")):
                history = await routes.kalshi_prediction_history()
            self.assertEqual(history["incorrect"],1)
            self.assertEqual(history["pending"],0)
            self.assertEqual(history["history"][0]["official_result"],"no")
            self.assertEqual(history["total"],1)

if __name__=="__main__":
    unittest.main()
