use std::{cell::RefCell,io::{Error,ErrorKind,Result},rc::Rc,time::Duration};
use tokio::{net::{TcpListener,TcpStream},task::LocalSet};
async fn put(s:&TcpStream,mut b:&[u8])->Result<()>{
    while !b.is_empty(){match s.try_write(b){Ok(n)=>b=&b[n..],Err(e) if e.kind()==ErrorKind::WouldBlock=>s.writable().await?,Err(e)=>return Err(e)}}
    Ok(())
}
async fn serve(s:TcpStream,shared:Rc<RefCell<Vec<u8>>>)->Result<()>{
    s.set_nodelay(true)?;
    let mut rest:Vec<u8>=Vec::new();
    loop{
        s.readable().await?;
        let mut held:Option<Vec<u8>>=None;
        {
            let mut b=shared.borrow_mut();
            let kept=rest.len();b[..kept].copy_from_slice(&rest);
            let n=match s.try_read(&mut b[kept..]){Ok(0)=>return Err(Error::from(ErrorKind::UnexpectedEof)),Ok(n)=>n+kept,Err(e) if e.kind()==ErrorKind::WouldBlock=>continue,Err(e)=>return Err(e)};
            let mut at=0;let mut slow=false;
            while n-at>=4{let size=u32::from_le_bytes(b[at..at+4].try_into().unwrap()) as usize+4;if n-at<size{break}if u32::from_le_bytes(b[at+4..at+8].try_into().unwrap())>0{slow=true}at+=size}
            if at>0{
                if slow{held=Some(b[..at].to_vec())}
                else{match s.try_write(&b[..at]){Ok(k) if k==at=>{},Ok(k)=>held=Some(b[k..at].to_vec()),Err(e) if e.kind()==ErrorKind::WouldBlock=>held=Some(b[..at].to_vec()),Err(e)=>return Err(e)}}
            }
            if n>at{rest=b[at..n].to_vec()}else{rest=Vec::new()}
        }
        if let Some(h)=held{
            let d=if h.len()>=8{u32::from_le_bytes(h[4..8].try_into().unwrap())}else{0};
            if d>0&&d<60000{tokio::time::sleep(Duration::from_millis(d as u64)).await}
            put(&s,&h).await?;
        }
    }
}
#[tokio::main(flavor="current_thread")]
async fn main(){
    let set=LocalSet::new();
    set.run_until(async{
        let l=TcpListener::bind(("127.0.0.1",std::env::args().nth(1).unwrap().parse().unwrap())).await.unwrap();
        let shared=Rc::new(RefCell::new(vec![0u8;65536]));
        loop{let (s,_)=l.accept().await.unwrap();let b=shared.clone();tokio::task::spawn_local(async move{let _=serve(s,b).await;});}
    }).await
}
