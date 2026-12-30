import socket,struct,sys,time,random
port=int(sys.argv[1])
def frame(n,delay=0):return struct.pack('<II',n,delay)+random.randbytes(n-4)
def get(s,n):
    b=b''
    while len(b)<n:
        d=s.recv(n-len(b));assert d;b+=d
    return b
for turn in range(3):
    s=socket.create_connection(('127.0.0.1',port));f=frame(300)
    for i in range(len(f)):s.sendall(f[i:i+1]);
    assert get(s,len(f))==f
    many=[frame(random.randint(4,3000)) for _ in range(500)];blob=b''.join(many);s.sendall(blob[:len(blob)//2]);time.sleep(.05);s.sendall(blob[len(blob)//2:]);assert get(s,len(blob))==blob
    s.close()
late=socket.create_connection(('127.0.0.1',port));soon=socket.create_connection(('127.0.0.1',port))
late.sendall(frame(8,2000));time.sleep(.05);t=time.time();soon.sendall(frame(8,50));get(soon,12);took=time.time()-t;assert .045<took<.2,took
slow=socket.create_connection(('127.0.0.1',port));slow.settimeout(.5);sent=0;big=frame(60000)
try:
    while sent<1000:slow.sendall(big);sent+=1
except TimeoutError:pass
gone=[socket.create_connection(('127.0.0.1',port)) for _ in range(300)]
for g in gone:g.sendall(frame(8,300))
for g in gone:g.close()
assert sent<900,sent
slow.settimeout(20);back=0
while back<sent*len(big):back+=len(slow.recv(1<<20))
stuck=socket.create_connection(('127.0.0.1',port));stuck.settimeout(.5)
try:
    while True:stuck.sendall(big)
except TimeoutError:pass
stuck.close();slow.close();time.sleep(.6)
s=socket.create_connection(('127.0.0.1',port));f=frame(1000);s.sendall(f);assert get(s,len(f))==f
get(late,12);print('tasks handle split, joined, slow and closed connections. A slow peer sent',sent,'large messages before it had to wait')
