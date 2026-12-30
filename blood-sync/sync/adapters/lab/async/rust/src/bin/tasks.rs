use std::time::Duration;
use tokio::{io::{AsyncReadExt,AsyncWriteExt,BufReader},net::{TcpListener,TcpStream}};
async fn serve(mut s:TcpStream)->std::io::Result<()>{
    s.set_nodelay(true)?;
    let (r,mut w)=s.split();let mut r=BufReader::new(r);
    loop{
        let n=r.read_u32_le().await? as usize;
        let mut b=vec![0u8;n+4];b[..4].copy_from_slice(&(n as u32).to_le_bytes());
        r.read_exact(&mut b[4..]).await?;
        let d=u32::from_le_bytes(b[4..8].try_into().unwrap());
        if d>0{tokio::time::sleep(Duration::from_millis(d as u64)).await}
        w.write_all(&b).await?;
    }
}
#[tokio::main(flavor="current_thread")]
async fn main(){
    let l=TcpListener::bind(("127.0.0.1",std::env::args().nth(1).unwrap().parse().unwrap())).await.unwrap();
    loop{let (s,_)=l.accept().await.unwrap();tokio::spawn(async move{let _=serve(s).await;});}
}
