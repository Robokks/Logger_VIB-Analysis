//! Experimental single-link C7 Network Streams numeric-array reader.
use crate::{OK,INVALID,CLOSED};
use std::{io::{Read,Write},net::{TcpStream,SocketAddr},time::Duration,collections::VecDeque};
const MAX:usize=32*1024*1024;
fn le(x:u32)->[u8;4]{x.to_le_bytes()}
fn u(b:&[u8],i:usize)->Option<u32>{Some(u32::from_le_bytes(b.get(i..i+4)?.try_into().ok()?))}
fn string(s:&[u8])->Vec<u8>{let mut b=le(s.len() as u32).to_vec();b.extend(s);b}
fn frame(t:u8,f:u16,a:u16,b:u16,p:&[u8])->Vec<u8>{
 let mut v=b"C7".to_vec();v.extend((p.len() as u32).to_be_bytes());v.extend(f.to_be_bytes());v.extend([t,1]);v.extend(a.to_be_bytes());v.extend(b.to_be_bytes());v.extend(p);v
}
fn send(s:&mut TcpStream,t:u8,p:&[u8])->Option<()>{s.write_all(&frame(t,0,1001,1001,p)).ok()}
fn recv(s:&mut TcpStream)->Option<(u8,Vec<u8>)>{
 let mut h=[0;14];s.read_exact(&mut h).ok()?;if &h[..2]!=b"C7"||h[9]!=1{return None;}
 let n=u32::from_be_bytes(h[2..6].try_into().ok()?) as usize;if n>MAX{return None;}
 let mut p=vec![0;n];s.read_exact(&mut p).ok()?;Some((h[8],p))
}
fn expect(s:&mut TcpStream,t:u8)->Option<Vec<u8>>{
 for _ in 0..32{let (k,p)=recv(s)?;if k==t{return Some(p);}if k!=0xdf||!p.is_empty(){return None;}}None
}
fn decode(b:&[u8],kind:u32,count:usize)->Option<Vec<f32>>{
 let width=match kind{0=>4,1=>8,_=>return None};
 if b.len()!=4+count.checked_mul(width)?||u(b,0)? as usize!=b.len(){return None;}
 let v:Vec<f32>=b[4..].chunks_exact(width).map(|x|if kind==0{f32::from_le_bytes(x.try_into().unwrap())}else{f64::from_le_bytes(x.try_into().unwrap()) as f32}).collect();
 v.iter().all(|x|x.is_finite()).then_some(v)
}
#[no_mangle]
pub unsafe extern "C" fn ve_ns_decode_array(kind:u32,input:*const u8,len:usize,out:*mut f32,count:usize)->i32{
 if input.is_null()||out.is_null()||len>MAX||count==0||count>2_621_440{return INVALID;}
 let Some(v)=decode(std::slice::from_raw_parts(input,len),kind,count)else{return INVALID;};
 std::ptr::copy_nonoverlapping(v.as_ptr(),out,count);OK
}
pub struct Reader{socket:TcpStream,local:u32,remote:u32,remote_id:[u8;8],id:[u8;8],kind:u32,count:usize,depth:usize,pending:VecDeque<Vec<f32>>,closed:bool}
impl Reader{
 fn handles(&self,n:u32)->Vec<u8>{[le(self.local),le(self.remote),le(n)].concat()}
 fn open(addr:SocketAddr,w:&[u8],r:&[u8],id:[u8;8],kind:u32,count:usize,depth:usize,timeout:u32)->Option<Self>{
  let dur=Duration::from_millis(timeout as u64);let mut s=TcpStream::connect_timeout(&addr,dur).ok()?;
  s.set_read_timeout(Some(dur)).ok()?;s.set_write_timeout(Some(dur)).ok()?;s.set_nodelay(true).ok()?;
  s.write_all(&frame(0xe0,0,0x03f9,0,&[])).ok()?;expect(&mut s,0xe1)?;
  s.write_all(&frame(0xdf,1,0x03f9,0x03fa,&[0xd0,7,0,0,10,0,0,0])).ok()?;
  let mut svc=string(b"__NI_DEFAULT_STREAM_LISTENER_NAME__/NW_STREAMS");svc.extend([0xe9,3,2]);
  s.write_all(&frame(0xe3,0,0x03f9,0x03fa,&svc)).ok()?;expect(&mut s,0xdf)?;
  if u(&expect(&mut s,0xe4)?,0)?!=0{return None;}
  let local=0x00600001;let td=[14,0,0,0,0,8,1,0,6,0,0,0,2,if kind==0{3}else{4}];
  let mut p=id.to_vec();p.extend(le(local));p.extend(string(w));p.extend(string(r));p.extend(le(td.len() as u32));p.extend(td);
  p.extend(le(depth as u32));p.extend(le(depth as u32));p.extend(le(1));p.extend([3,1,0x32,2,0x96,3,0xaf]);send(&mut s,1,&p)?;
  let p=expect(&mut s,2)?;if p.len()<33||p[8..16]!=id||u(&p,20)?!=local{return None;}
  let remote_id=p[..8].try_into().ok()?;let remote=u(&p,16)?;let accepted=u(&p,24)? as usize;if accepted==0||accepted>depth{return None;}
  let mut p=id.to_vec();p.extend(le(local));p.extend(le(remote));p.push(1);send(&mut s,3,&p)?;
  let mut p=id.to_vec();p.extend(le(local));p.extend(le(remote));p.extend(le(accepted as u32));p.extend(le(0));send(&mut s,5,&p)?;
  Some(Self{socket:s,local,remote,remote_id,id,kind,count,depth:accepted,pending:VecDeque::new(),closed:false})
 }
 fn next(&mut self)->Option<Vec<f32>>{
  while self.pending.is_empty(){
   let (t,p)=recv(&mut self.socket)?;
   match t{
    0xdf if p.is_empty()=>{},
    4=>{if p.len()!=16||u(&p,8)?!=self.remote||u(&p,12)?!=self.local{return None;}},
    6=>{
     if u(&p,0)?!=self.remote||u(&p,4)?!=self.local{return None;}
     let cnt=u(&p,8)? as usize;let size=4+self.count*(if self.kind==0{4}else{8});
     if cnt==0||cnt>self.depth||p.len()!=12+cnt.checked_mul(size)?{return None;}
     for a in p[12..].chunks_exact(size){self.pending.push_back(decode(a,self.kind,self.count)?);}
     let h=self.handles(cnt as u32);send(&mut self.socket,7,&h)?;
    },
    10=>{if p.len()==12&&p[..8]==self.id&&u(&p,8)?==self.local{send(&mut self.socket,11,&p)?;}return None;},
    _=>return None
   }
  }
  let v=self.pending.pop_front()?;let h=self.handles(1);send(&mut self.socket,8,&h)?;Some(v)
 }
}
#[no_mangle]
pub unsafe extern "C" fn ve_ns_open(ip:u32,port:u16,w:*const u8,wl:usize,r:*const u8,rl:usize,id:u64,kind:u32,count:usize,depth:u32,timeout:u32)->*mut Reader{
 if port==0||w.is_null()||r.is_null()||!(1..=1024).contains(&wl)||!(1..=1024).contains(&rl)||kind>1||count==0||count>2_621_440||!(1..=64).contains(&depth)||!(100..=60000).contains(&timeout)||count.checked_mul(depth as usize).map_or(true,|v|v>16_777_216){return std::ptr::null_mut();}
 let w=std::slice::from_raw_parts(w,wl);let r=std::slice::from_raw_parts(r,rl);
 if !w.starts_with(b"ni.dex://")||!r.starts_with(b"ni.dex://"){return std::ptr::null_mut();}
 Reader::open(SocketAddr::from((ip.to_be_bytes(),port)),w,r,id.to_le_bytes(),kind,count,depth as usize,timeout).map(|r|Box::into_raw(Box::new(r))).unwrap_or(std::ptr::null_mut())
}
#[no_mangle]
pub unsafe extern "C" fn ve_ns_read(h:*mut Reader,out:*mut f32,cap:usize)->i32{
 let Some(e)=h.as_mut()else{return INVALID;};if out.is_null()||cap<e.count{return INVALID;}if e.closed{return CLOSED;}
 match e.next(){Some(v)=>{std::ptr::copy_nonoverlapping(v.as_ptr(),out,v.len());OK},None=>{e.closed=true;let _=e.socket.shutdown(std::net::Shutdown::Both);-6}}
}
#[no_mangle]
pub unsafe extern "C" fn ve_ns_close(h:*mut Reader){
 if h.is_null(){return;}let mut e=Box::from_raw(h);if !e.closed{let mut p=e.remote_id.to_vec();p.extend(le(e.remote));let _=send(&mut e.socket,10,&p);let _=send(&mut e.socket,0xe5,&[]);}let _=e.socket.shutdown(std::net::Shutdown::Both);
}
