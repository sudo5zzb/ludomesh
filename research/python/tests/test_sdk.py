import unittest,time
from zeroduel.sdk import GameSession
class SDKTests(unittest.TestCase):
    def test_direct_game_session(self):
        with GameSession.host(bind="127.0.0.1",advertise="127.0.0.1") as a:
            with GameSession.join(a.card,bind="127.0.0.1",advertise="127.0.0.1") as b:
                a.accept_answer(b.card)
                limit=time.monotonic()+5
                while not (a.connected and b.connected) and time.monotonic()<limit:
                    a.poll();b.poll();time.sleep(.002)
                self.assertTrue(a.connected and b.connected)
                for i in range(60):
                    a.submit(i%6);b.submit((i+3)%6)
                    a.poll();b.poll()
                a.flush();b.flush()
                limit=time.monotonic()+5
                while min(a.state["tick"],b.state["tick"])<60 and time.monotonic()<limit:
                    a.poll();b.poll();time.sleep(.002)
                self.assertEqual(a.state["tick"],60)
                self.assertEqual(a.state["digest"],b.state["digest"])
                self.assertIsNone(a.peer.rendezvous);self.assertIsNone(b.peer.rendezvous)
if __name__=="__main__":unittest.main()
