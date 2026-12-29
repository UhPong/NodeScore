import unittest
from udp_score import series, metrics, combine


class Tests(unittest.TestCase):
    def test_spikes(self):
        stable=metrics([48]*300)
        rough=metrics([23]*298+[650,None])
        self.assertGreater(stable['game'],rough['game'])
        self.assertEqual((rough['slow'],rough['severe'],rough['missing']),(1,1,1))
        self.assertLess(combine(rough,stable)['game'],stable['game'])
        self.assertEqual(metrics([None]*300)['game'],0)
        self.assertEqual(metrics([10,11,None,80,81])['jit'],1)

    def test_schedule(self):
        now=[0.]
        sends=[]
        packets=[]
        def send(data):
            sends.append(now[0])
            i=len(sends)
            lag={1:.5,4:1.4,6:2.1}.get(i,.025)
            packets.append((now[0]+lag,bytes.fromhex('010100002112a442')+data[-12:]))
            packets.sort()
        def wait(read,w,x,t):
            if packets and packets[0][0]<=now[0]+t:
                now[0]=packets[0][0]
                return read,[],[]
            now[0]+=t
            return [],[],[]
        self.send=send
        self.recv=lambda size:packets.pop(0)[1]
        r=series(self,b'',lambda:now[0],lambda:None,lambda n:None,.5,wait)
        self.assertEqual(sends,[.5+i for i in range(303)])
        self.assertEqual((r['peak'],r['ms'],r['missing'],r['slow']),(1400,25,1,1))
        self.assertLess(now[0],305)


    def test_parallel_groups(self):
        import runpy, time, threading
        from unittest.mock import patch
        game = runpy.run_path('NodeScore.pyw')['game']
        barrier = threading.Barrier(2,timeout=3)
        def measure(port,n,k,clock):
            barrier.wait()
            return metrics(([50] if clock is time.perf_counter else [80])*n)
        with patch.dict(game.__globals__,measure=measure):
            result = game(0,300,'offline')
        self.assertEqual(result['ms'],50)
        self.assertEqual([g['ms'] for g in result['groups']],[80,50])
        self.assertEqual(result['game'],round(.7*82+.3*89))
        self.assertIn('600/600',result['udp'])
