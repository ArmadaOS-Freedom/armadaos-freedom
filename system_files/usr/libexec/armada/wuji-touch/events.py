"""Validate complete wuji_mt_frame reports; emit touch in native panel coordinates."""
import os, struct

SYN=(0,0,0)
UP=(1,330,0)
DOWN=(1,330,1)


def valid(ok):
    if not ok:raise ValueError('Invalid type-B transition')


class Frames:
    def __init__(self):
        self.active={}

    def release(self):
        if not self.active:return []
        out=[UP]
        for slot in self.active:out.extend([(3,47,slot),(3,57,-1)])
        self.active={}
        return out+[SYN]

    def convert(self, events):
        if not events:
            valid(not self.active)
            return []
        valid(3<=len(events)<=42 and events[-1]==SYN)
        button=events[0] if events[0] in (UP,DOWN) else None
        i=int(button is not None);end=len(events)-1
        out=[button] if button else []
        next_state={}; seen=set(); first=None
        while i<end:
            t,c,slot=events[i]; i+=1
            valid(t==3 and c==47 and 0<=slot<10 and slot not in seen and i<end)
            seen.add(slot);out.append((3,47,slot))
            track=self.active.get(slot)
            if events[i][:2]==(3,57):
                v=events[i][2];out.append(events[i]);i+=1
                if v==-1:
                    valid(track is not None)
                    continue
                valid(track is None and 1<=v<=65535 and v not in self.active.values())
                track=v
            valid(track is not None and track not in next_state.values() and i+1<end)
            valid(events[i][:2]==(3,53) and events[i+1][:2]==(3,54))
            x,y=events[i][2],events[i+1][2];i+=2
            valid(0<=x<16000 and 0<=y<25600)
            out.extend([(3,53,x),(3,54,y)])
            next_state[slot]=track
            if first is None:first=(x,y)
        valid(self.active.keys()<=seen and seen)
        valid(button==((DOWN if next_state else UP) if bool(self.active)!=bool(next_state) else None))
        if first:out.extend([(3,0,first[0]),(3,1,first[1])])
        self.active=next_state
        return out+[SYN]


def open_panel(name):
    from evdev import UInput, AbsInfo
    def axis(n):return AbsInfo(0,0,n,0,0,0)
    events={1:[330],3:[(0,axis(15999)),(1,axis(25599)),(47,axis(9)),
                      (53,axis(15999)),(54,axis(25599)),(57,axis(65535))]}
    return UInput(events,name=name,bustype=6,phys='armada/wuji-dvt2/native',input_props=[1])


def send(panel, rows):
    if not rows:return
    buf=b''.join(struct.pack('@llHHi',0,0,t,c,v) for t,c,v in rows)
    if os.write(panel.fd,buf)!=len(buf):raise OSError('short virtual touch write')
