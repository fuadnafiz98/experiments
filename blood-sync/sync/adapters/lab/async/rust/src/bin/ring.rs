use io_uring::{cqueue,opcode,types,IoUring,squeue};
use std::{collections::{BinaryHeap,VecDeque},cmp::Reverse,time::{Duration,Instant},sync::atomic::{AtomicU16,Ordering}};
const COUNT:u16=128;const SIZE:usize=16384;
struct Conn{fd:i32,rest:Vec<u8>,out:Vec<u8>,flight:Option<Vec<u8>>,from:usize}
struct Pool{ring:*mut types::BufRingEntry,mem:*mut u8,tail:u16}
impl Pool{
    fn give(&mut self,id:u16){unsafe{let e=&mut *self.ring.add((self.tail&(COUNT-1)) as usize);e.set_addr(self.mem.add(id as usize*SIZE) as u64);e.set_len(SIZE as u32);e.set_bid(id);}self.tail=self.tail.wrapping_add(1);}
    fn publish(&self){unsafe{(*(types::BufRingEntry::tail(self.ring) as *const AtomicU16)).store(self.tail,Ordering::Release)}}
}
const ACCEPT:u64=1<<60;const SEND:u64=1<<61;
fn main(){
    let l=std::net::TcpListener::bind(("127.0.0.1",std::env::args().nth(1).unwrap().parse().unwrap())).unwrap();
    use std::os::fd::AsRawFd;let lfd=l.as_raw_fd();unsafe{libc::listen(lfd,1024)};
    let mut ring:IoUring=IoUring::builder().setup_single_issuer().setup_defer_taskrun().setup_cqsize(2048).build(512).unwrap();
    let map=|n:usize|unsafe{let p=libc::mmap(std::ptr::null_mut(),n,libc::PROT_READ|libc::PROT_WRITE,libc::MAP_PRIVATE|libc::MAP_ANONYMOUS,-1,0);assert!(p!=libc::MAP_FAILED);p};
    let mut pool=Pool{ring:map(4096) as *mut _,mem:map(COUNT as usize*SIZE) as *mut u8,tail:0};
    unsafe{ring.submitter().register_buf_ring_with_flags(pool.ring as u64,COUNT,0,0).unwrap()};
    for i in 0..COUNT{pool.give(i)}pool.publish();
    let mut conns:Vec<Conn>=Vec::new();let mut free:Vec<usize>=Vec::new();let mut spare:Vec<Vec<u8>>=Vec::new();
    let mut late:BinaryHeap<Reverse<(Instant,usize)>>=BinaryHeap::new();let mut backlog:VecDeque<squeue::Entry>=VecDeque::new();
    backlog.push_back(opcode::AcceptMulti::new(types::Fd(lfd)).build().user_data(ACCEPT));
    fn arm(fd:i32,i:usize)->squeue::Entry{opcode::RecvMulti::new(types::Fd(fd),0).build().user_data(i as u64)}
    fn send(c:&mut Conn,i:usize)->Option<squeue::Entry>{
        if c.flight.is_some()||c.out.is_empty(){return None}
        let b=std::mem::take(&mut c.out);c.from=0;let e=opcode::Send::new(types::Fd(c.fd),b.as_ptr(),b.len() as u32).flags(libc::MSG_NOSIGNAL).build().user_data(SEND|i as u64);c.flight=Some(b);Some(e)
    }
    loop{
        while let Some(e)=backlog.front(){if unsafe{ring.submission().push(e)}.is_err(){ring.submit().unwrap();continue}backlog.pop_front();}
        pool.publish();
        let r=if let Some(Reverse((t,_)))=late.peek(){
            let left=t.saturating_duration_since(Instant::now());let ts=types::Timespec::from(left);
            ring.submitter().submit_with_args(if left.is_zero(){0}else{1},&types::SubmitArgs::new().timespec(&ts))
        }else{ring.submit_and_wait(1)};
        if let Err(e)=r{if ![libc::ETIME,libc::EINTR,libc::EBUSY].contains(&e.raw_os_error().unwrap()){panic!("{e}")}}
        let (submitter,mut sq,cq)=ring.split();
        let mut put=|e:squeue::Entry|{if unsafe{sq.push(&e)}.is_err(){sq.sync();submitter.submit().unwrap();sq.sync();unsafe{sq.push(&e).unwrap()}}};
        for c in cq{
            let (u,res,flags)=(c.user_data(),c.result(),c.flags());
            if u&ACCEPT!=0{
                if res>=0{let one:i32=1;unsafe{libc::setsockopt(res,libc::IPPROTO_TCP,libc::TCP_NODELAY,&one as *const _ as _,4)};
                    let conn=Conn{fd:res,rest:Vec::new(),out:Vec::new(),flight:None,from:0};
                    let i=if let Some(i)=free.pop(){conns[i]=conn;i}else{conns.push(conn);conns.len()-1};put(arm(res,i));}
                if !cqueue::more(flags){put(opcode::AcceptMulti::new(types::Fd(lfd)).build().user_data(ACCEPT));}
                continue
            }
            let i=(u&0xffff_ffff) as usize;let conn=&mut conns[i];
            if u&SEND!=0{
                let b=conn.flight.take().unwrap();
                if res<=0{continue}
                conn.from+=res as usize;
                if conn.from<b.len(){put(opcode::Send::new(types::Fd(conn.fd),unsafe{b.as_ptr().add(conn.from)},(b.len()-conn.from) as u32).flags(libc::MSG_NOSIGNAL).build().user_data(SEND|i as u64));conn.flight=Some(b);continue}
                if spare.len()<1024&&b.capacity()<=65536{spare.push(b)}
                if let Some(e)=send(conn,i){put(e)}
                continue
            }
            if res<=0{
                if res== -libc::ENOBUFS{put(arm(conn.fd,i));continue}
                if conn.fd>=0{unsafe{libc::close(conn.fd)};conn.fd= -1;conn.rest=Vec::new();if conn.flight.is_none(){free.push(i)}}
                continue
            }
            let id=cqueue::buffer_select(flags).unwrap();
            let got=unsafe{std::slice::from_raw_parts(pool.mem.add(id as usize*SIZE),res as usize)};
            if conn.out.capacity()==0{if let Some(mut b)=spare.pop(){b.clear();conn.out=b}}
            let joined;let data=if conn.rest.is_empty(){got}else{let mut j=std::mem::take(&mut conn.rest);j.extend_from_slice(got);joined=j;&joined[..]};
            let mut at=0;let mut delay=0;
            while data.len()-at>=4{let n=u32::from_le_bytes(data[at..at+4].try_into().unwrap()) as usize+4;if data.len()-at<n{break}delay=u32::from_le_bytes(data[at+4..at+8].try_into().unwrap());at+=n}
            conn.out.extend_from_slice(&data[..at]);if at<data.len(){conn.rest=data[at..].to_vec()}
            pool.give(id);
            if !cqueue::more(flags){put(arm(conn.fd,i))}
            if delay>0{late.push(Reverse((Instant::now()+Duration::from_millis(delay as u64),i)))}
            else if let Some(e)=send(conn,i){put(e)}
        }
        while let Some(Reverse((t,i)))=late.peek().copied(){if t>Instant::now(){break}late.pop();if let Some(e)=send(&mut conns[i],i){put(e)}}
    }
}
