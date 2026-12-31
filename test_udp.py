import unittest
from udp_score import batch_series, metrics, combine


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
        r=batch_series({0:self},b'',lambda:now[0],lambda:None,lambda n:None,.5,wait)[0]
        self.assertEqual(sends,[.5+i for i in range(303)])
        self.assertEqual((r['peak'],r['ms'],r['missing'],r['slow']),(1400,25,1,1))
        self.assertLess(now[0],305)


    def test_parallel_groups(self):
        import runpy, time, threading
        from unittest.mock import patch
        run = runpy.run_path('NodeScore.pyw')['run']
        env=run.__globals__
        barrier=threading.Barrier(2,timeout=3)
        batches=[]
        def group(outs,clock,progress):
            barrier.wait()
            if clock is time.perf_counter:batches.append(list(outs))
            return {key:metrics([50 if clock is time.perf_counter else 80]*300) for key in outs}
        with patch.dict(env,deep_group=group,outbound=lambda row:row):
            run(list(range(13)),list(range(13)),'游戏',300)
        self.assertEqual(batches,[list(range(6)),list(range(6,12)),[12]])
        results=[v for kind,k,v in env['Q'].queue if kind=='result']
        self.assertEqual(len(results),13)
        for result in results:
            self.assertEqual(result['ms'],50)
            self.assertEqual([g['ms'] for g in result['groups']],[80,50])
            self.assertEqual(result['game'],round(.7*82+.3*89))
            self.assertIn('600/600',result['udp'])

    def test_six_sockets(self):
        now=[0.]
        class Socket:
            def __init__(self,i):
                self.i=i
                self.sent=[]
                self.packet=None
            def send(self,p):
                self.sent.append(now[0])
                self.packet=bytes.fromhex('010100002112a442')+p[-12:]
            def recv(self,size):
                reply,self.packet=self.packet,None
                return reply
        sockets={i:Socket(i) for i in range(6)}
        def wait(read,w,x,timeout):
            ready=[s for s in read if s.packet]
            now[0]+=.03 if ready else timeout
            return ready,[],[]
        r=batch_series(sockets,b'',lambda:now[0],lambda:None,lambda _:None,0,wait)
        for i in sockets:
            self.assertEqual(sockets[i].sent,list(range(303)))
            self.assertEqual(r[i]['ms'],30)
            self.assertEqual(r[i]['missing'],0)
        with self.assertRaises(InterruptedError):
            batch_series(sockets,b'',lambda:now[0],lambda:(_ for _ in ()).throw(InterruptedError),print,0,wait)
