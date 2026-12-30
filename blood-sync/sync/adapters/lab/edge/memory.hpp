#pragma once
#include <sys/random.h>
#include <sys/signalfd.h>
#include <fstream>
#include <map>
#include <sstream>
#include <string_view>

constexpr size_t kEditBytes=65536,kEditOverhead=192,kPageBytes=4096,kBacklogBytes=16384;
constexpr u64 kPageNs=30'000'000'000;

struct Pass{
  std::string tenant,user,device;
  std::map<std::string,u32> rooms;
  u64 expires=0;
  bool write=false;
  std::shared_ptr<std::atomic<size_t>> used;
  bool operator==(const Pass& o)const{return tenant==o.tenant&&user==o.user&&device==o.device&&rooms==o.rooms&&expires==o.expires&&write==o.write;}
};
struct Member{
  std::shared_ptr<const Pass> pass;
  std::string room;
  double tokens=60;
  u64 last=0,page=0,pageAt=0;
  bool paging=false;
};
struct Kept{
  std::string generation;
  std::vector<std::shared_ptr<const Event>> edits;
  std::unordered_map<Digest,u32,DigestHash> seen;
  size_t bytes=0;
  std::shared_ptr<std::atomic<size_t>> used;
  u64 emptyAt=0;
};

bool valid(std::string_view s){
  if(s.empty()||s.size()>64)return false;
  for(const char c:s)if(!((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')||c=='_'||c=='-'))return false;
  return true;
}
bool number(std::string_view s,u64& n){
  if(s.empty()||s.size()>19||(s.size()>1&&s[0]=='0'))return false;
  n=0;for(const char c:s){if(c<'0'||c>'9')return false;n=n*10+(c-'0');}
  return true;
}
struct Request{std::string_view v,room,g,op,id,data,after,next;};
bool parse(std::string_view s,Request& to){
  size_t at=0;
  auto blank=[&]{while(at<s.size()&&(s[at]==' '||s[at]=='\t'||s[at]=='\n'||s[at]=='\r'))at++;};
  auto take=[&](char c){blank();if(at>=s.size()||s[at]!=c)return false;at++;return true;};
  auto text=[&](std::string_view& out){
    if(!take('"'))return false;
    const auto from=at;
    while(at<s.size()&&s[at]!='"'){if(s[at]=='\\'||(u8)s[at]<32)return false;at++;}
    if(at>=s.size())return false;
    out=s.substr(from,at++-from);return true;
  };
  if(!take('{'))return false;
  for(;;){
    std::string_view name,value;
    if(!text(name)||!take(':'))return false;
    blank();
    if(name=="v"){const auto from=at;while(at<s.size()&&s[at]>='0'&&s[at]<='9')at++;value=s.substr(from,at-from);}
    else if(!text(value))return false;
    auto field=name=="v"?&to.v:name=="room"?&to.room:name=="g"?&to.g:name=="op"?&to.op:name=="id"?&to.id:name=="data"?&to.data:name=="after"?&to.after:name=="next"?&to.next:nullptr;
    if(!field||field->data())return false;
    *field=value;
    if(take(','))continue;
    if(!take('}'))return false;
    blank();return at==s.size();
  }
}
bool decode(std::string_view s,std::string& out){
  if(s.empty()||s.size()%4||s.size()>(kEditBytes+2)/3*4)return false;
  out.resize(s.size()/4*3);
  const int n=EVP_DecodeBlock((u8*)&out[0],(const u8*)s.data(),s.size());
  const int pad=s[s.size()-1]!='='?0:s[s.size()-2]!='='?1:2;
  if(n<0||n-pad<1||size_t(n-pad)>kEditBytes)return false;
  out.resize(n-pad);
  std::string again(s.size()+1,0);
  EVP_EncodeBlock((u8*)&again[0],(const u8*)out.data(),out.size());
  return !s.compare(0,s.size(),again.data(),s.size());
}
std::string randomName(){
  u8 raw[16];check(getrandom(raw,sizeof raw,0)==sizeof raw,"random");
  static const char* hex="0123456789abcdef";std::string out;
  for(const u8 b:raw){out+=hex[b>>4];out+=hex[b&15];}
  return out;
}
bool readAccess(const char* path,std::unordered_map<Digest,std::shared_ptr<const Pass>,DigestHash>& to){
  static std::unordered_map<std::string,u32> ids;
  static std::unordered_map<std::string,std::shared_ptr<std::atomic<size_t>>> spent;
  std::unordered_set<std::string> tenants;
  std::ifstream file(path);std::string line;
  if(!file)return false;
  while(std::getline(file,line)){
    if(line.empty()||line[0]=='#')continue;
    std::istringstream words(line);std::string hash,rooms,expires,write,extra,room;
    auto pass=std::make_shared<Pass>();Digest who;
    if(!(words>>hash>>pass->tenant>>pass->user>>pass->device>>rooms>>expires>>write)||words>>extra)return false;
    if(hash.size()!=64||hash.find_first_not_of("0123456789abcdef")!=std::string::npos||!valid(pass->tenant)||!valid(pass->user)||!valid(pass->device)||
       !number(expires,pass->expires)||(write!="read"&&write!="write"))return false;
    for(int i=0;i<32;i++)who[i]=std::stoi(hash.substr(2*i,2),nullptr,16);
    pass->write=write=="write";tenants.insert(pass->tenant);
    auto& used=spent[pass->tenant];if(!used)used=std::make_shared<std::atomic<size_t>>(0);pass->used=used;
    for(std::istringstream list(rooms);std::getline(list,room,',');){
      if(!valid(room))return false;
      pass->rooms[room]=ids.emplace(pass->tenant+'/'+room,ids.size()).first->second;
    }
    if(pass->rooms.empty()||!to.emplace(who,std::move(pass)).second)return false;
  }
  if(file.bad())return false;
  tenantLimit=tenants.size()>1?keptLimit/2:keptLimit;return true;
}
