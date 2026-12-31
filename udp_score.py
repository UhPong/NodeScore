import math
import os
import select
import statistics
import time


def metrics(series):
    valid = sorted(v for v in series if v is not None)
    n = len(series)
    deltas = [abs(a-b) for a,b in zip(series, series[1:])
              if a is not None and b is not None]
    jitter = statistics.mean(deltas) if deltas else None
    median = statistics.median(valid) if valid else None
    loss = 100 * (n-len(valid)) / n
    def pct(p):
        return valid[math.ceil(len(valid)*p)-1] if valid else None
    slow = sum(x > 100 for x in valid)
    severe = sum(x > 150 for x in valid)
    peak = max(valid, default=None)
    score = 0
    if jitter is not None:
        # Count only occasional spikes above the normal latency floor.
        spikes = sum(x > max(100, median+40) for x in valid)
        major = sum(x > max(150, median+80) for x in valid)
        penalty = (median*.22 + min(20, jitter*.8) + min(45, loss*7)
                   + min(15, (pct(.95)-median)*.12)
                   + min(24, (spikes+major)*180/n)
                   + min(12, max(0, peak-median-80)*.025))
        score = max(0, round(100-penalty))
    return dict(game=score, ms=median, jit=round(jitter,2) if jitter is not None else None,
                p95=pct(.95), p99=pct(.99), peak=peak, slow=slow, severe=severe,
                loss=round(loss,2), missing=n-len(valid), n=n, udp=f'{len(valid)}/{n} 回包')


def combine(a,b):
    # High-resolution measurements are the displayed primary series.
    result = b.copy()
    result.update(groups=[a,b], rule=2, game=round(.7*min(a['game'],b['game'])+
                                                  .3*max(a['game'],b['game'])))
    result['udp'] = f"深测 {600-a['missing']-b['missing']}/600"
    return result


def batch_series(sockets, header, clock, check, progress, offset, wait=select.select):
    pending = {}
    values = {key:[None]*300 for key in sockets}
    readers=list(sockets.values())
    start = clock()+3+offset

    def receive(until):
        while True:
            check()
            left = until-clock()
            if left <= 0:
                return
            for sock in wait(readers, [], [], min(.15,left))[0]:
                packet = sock.recv(4096)
                now = clock()
                pos = packet.find(bytes.fromhex('2112a442'))
                if pos < 4 or packet[pos-4:pos-2] != bytes.fromhex('0101'):
                    continue
                token = packet[pos+4:pos+16]
                if token not in pending:continue
                key,index,sent = pending[token]
                if sockets[key] is not sock:continue
                del pending[token]
                if index >= 0 and now-sent <= 2:
                    values[key][index] = round((now-sent)*1000,1)

    for j in range(-3,300):
        receive(start+j)
        for key,sock in sockets.items():
            token = os.urandom(12)
            pending[token] = (key,j,clock())
            sock.send(header+token)
        if j >= 0 and (j+1)%5 == 0:
            progress(j+1)
    receive(start+301.1)
    return {key:metrics(v) for key,v in values.items()}
