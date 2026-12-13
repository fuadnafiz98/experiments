import { petals } from "./petals.js";
import { illumination } from "./illumination.js";
import { orchidVertices, orchidIndices } from "./orchid.js";
export function orchid(canvas) {
const gl = canvas.getContext('webgl2', { alpha: false, antialias: false });
const divisions = 36;

// Sweep a curled cross-section along both edge splines. Compute normals
// on the deformed surface so highlights follow the rolling petal tips.
const vertex = `#version 300 es
layout(location=0) in vec3 model;
layout(location=1) in vec3 modelNormal;
layout(location=2) in float material;
uniform int part;
uniform vec2 tilt;
uniform vec4 edges[5];
uniform vec3 depth[5];
uniform vec3 origin;
uniform float rotation;
uniform int count;
uniform float opening;
uniform vec4 lobes[90];
out float indirect;
flat out int kind;
out vec3 normal;
out vec2 uv;

vec3 surface(float u, float v) {
  float s = clamp(v,0.,1.)*4.;
  int j = min(int(s),3);
  float f = s-float(j);
  vec4 w = .5*vec4(f*(-1.+f*(2.-f)), 2.+f*f*(-5.+3.*f),
                   f*(1.+f*(4.-3.*f)), f*f*(f-1.));
  int i = max(0,j-1), k = min(4,j+2);
  vec4 rail = mat4(edges[i],edges[j],edges[j+1],edges[k])*w;
  vec3 rib = mat4x3(depth[i],depth[j],depth[j+1],depth[k])*w;
  float a = u*1.48;
  float sweep = sin(a);
  float ridge = cos(a) * (1. + .12*sin(6.*a+v*5.) + .027*sin(14.*a-v*7.));
  vec2 xy = mix(rail.xy,rail.zw,.5+.5*sweep);
  // Round the free end without blunting the long edges of a folded leaf.
  float tip = min(1.,s);
  xy += (edges[1].zw-edges[1].xy)*sweep*.42*sqrt(tip)*(1.-tip)*(1.-tip);
  float z = rib.x + rib.y*sweep + rib.z*ridge;
  xy.y += rib.z*.11*sin(4.*a+v*7.);
  float c = cos(rotation), r = sin(rotation);
  return origin + vec3(mat2(c,r,-r,c)*xy,z);
}
mat2 rotate(float a) {
  float c = cos(a), s = sin(a);
  return mat2(c,s,-s,c);
}

void orchid() {
  // Model coordinates are X across, Y toward the viewer, Z down the lip.
  vec3 p = model.xzy*.001;
  vec3 n = modelNormal.xzy;
  kind = int(material);
  vec3 scale = vec3(14.,6.,7.);
  if (kind==5) scale = vec3(4.2,3.8,7.);
  if (kind==8) scale = vec3(10.,9.,7.);
  p *= scale;
  n /= scale;
  p.z -= 71.;
  // Turn the two upright side lobes outward as the blossom opens.
  if (kind==2 || kind==6) p.y -= 32.;
  if (kind==8) p.xy += vec2(32.,-29.);
  float curl = .011 + .004*tilt.x;
  p.y += curl*p.x*p.x;
  n.x -= 2.*curl*p.x*n.y;
  p.yz = rotate(tilt.x)*p.yz;
  n.yz = rotate(tilt.x)*n.yz;
  p.xz = rotate(tilt.y)*p.xz;
  n.xz = rotate(tilt.y)*n.xz;
  p.xy = rotate(rotation)*p.xy;
  n.xy = rotate(rotation)*n.xy;
  normal = normalize(n);
  uv = model.xz*vec2(.00014,.000055);
  indirect = 0.;
  p += origin;
  gl_Position = vec4(p.xy/vec2(330.,-185.625)+vec2(-.96,.76),-p.z/400.,1.);
}
void main() {
  if (part==9) { orchid(); return; }
  kind = 0;
  const int size = ${divisions};
  float u = 2.*float(gl_VertexID%(size+1))/float(size)-1.;
  float v = float(gl_VertexID/(size+1))/float(size);
  uv = vec2(u,v);
  vec3 position = surface(u,v);
  // Evaluate the soft shadows in material space, before rasterization.
  indirect = 0.;
  for(int i=0; i<count; ++i) {
    vec4 center = lobes[3*i];
    vec3 d = vec3(.5+.5*u,v,opening)-center.xyz;
    vec3 q = d*lobes[3*i+1].xyz;
    q.x += dot(lobes[3*i+2].xy,d.yz);
    q.y += lobes[3*i+2].z*d.z;
    indirect += center.w*exp(-dot(q,q));
  }
  vec3 across = surface(u+.002,v)-surface(u-.002,v);
  vec3 along = surface(u,v+.002)-surface(u,v-.002);
  normal = normalize(cross(across,along));
  gl_Position = vec4(position.xy/vec2(330.,-185.625)+vec2(-.96,.76),-position.z/400.,1.);
}`;

const fragment = `#version 300 es
precision highp float;
in vec3 normal;
in float indirect;
flat in int kind;
in vec2 uv;
uniform float opacity;
out vec4 color;

float grain(vec2 p) {
  vec3 a = fract(vec3(p.xyx)*.1031);
  a += dot(a,a.yzx+33.33);
  return fract((a.x+a.y)*a.z)-.5;
}
void main() {
  vec3 n = normalize(normal);
  if(n.z<0.) n=-n;
  float u = uv.x, v = uv.y;
  float key = dot(n,normalize(vec3(.68,-.52,.65)));
  float gloss = pow(max(0.,dot(n,normalize(vec3(.38,-.24,1.)))),18.);
  float rim = pow(1.-n.z,3.);
  float ink = .5-.106*key-.043*gloss+.085*rim+indirect;
  ink += .032*tanh(7.*(ink-.47));
  if(kind!=0) {
    ink = .65-.21*key-.12*gloss-.4*rim+.11*sin(n.x*9.+n.y*6.);
    ink -= .24*exp(-100.*(v-.16)*(v-.16));
    ink += .22*exp(-110.*(v-.33)*(v-.33));
    ink += .31*exp(-240.*(v-.52)*(v-.52));
    if(kind==5) ink = mix(.28,1.03,smoothstep(.52,.87,n.z))-.09*gloss;
    if(kind==8) ink = .99-.21*gloss-.65*rim;
  }
  float veins = sin(51.*u+3.*sin(9.*v)+u*v*21.) + .45*sin(102.*u-9.*v);
  ink += .014*veins + .041*grain(floor(uv*vec2(156.,225.)));
  const int bayer[16] = int[16](11,4,8,7, 1,14,2,13, 9,6,10,5, 3,12,0,15);
  ivec2 cell = ivec2(gl_FragCoord.x,${canvas.height}.-gl_FragCoord.y);
  float threshold = (float(bayer[(cell.y%4)*4+cell.x%4])+.5)/16.;
  float dotInk = mix(clamp(ink,0.,1.),smoothstep(threshold-.017,threshold+.017,ink),.0);
  // Chroma bleeds farther through the paper than the individual ink cells.
  float tint = clamp(ink,0.,1.);
  vec3 pigment = vec3(.39,.42,.2)*dotInk + vec3(.01,.04,-.14)*tint;
  color = vec4(1.-pigment*opacity,1.);
}`;

const program = gl.createProgram();
for (const [stage,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]) {
  const shader = gl.createShader(stage);
  gl.shaderSource(shader,source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
  gl.attachShader(program,shader);
}
gl.linkProgram(program);
if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
gl.useProgram(program);
gl.enable(gl.DEPTH_TEST);
gl.clearColor(1,1,1,1);

// All petals share one grid. Primitive restart separates the row strips.
const indices = [];
for (let row=0; row<divisions; row++) {
  for (let col=0; col<=divisions; col++) {
    const i = row*(divisions+1)+col;
    indices.push(i,i+divisions+1);
  }
  indices.push(0xffff);
}
gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer());
gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices),gl.STATIC_DRAW);

const orchidMesh = gl.createVertexArray();
gl.bindVertexArray(orchidMesh);
gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
gl.bufferData(gl.ARRAY_BUFFER,orchidVertices,gl.STATIC_DRAW);
gl.vertexAttribPointer(0,3,gl.SHORT,false,14,0);
gl.vertexAttribPointer(1,3,gl.SHORT,true,14,6);
gl.vertexAttribPointer(2,1,gl.SHORT,false,14,12);
for (let i=0;i<3;i++) gl.enableVertexAttribArray(i);
gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer());
gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,orchidIndices,gl.STATIC_DRAW);
gl.bindVertexArray(null);

const uniform = Object.fromEntries(['edges','depth','rotation','origin','part','opening','lobes','count','opacity','tilt'].map(name =>
  [name, gl.getUniformLocation(program,name)]));
const lighting = illumination.map(group => new Float32Array(group.flatMap(
  ([u,v,t,x,y,z,xy,xt,yt,strength]) => [u,v,t,strength,x,y,z,0,xy,xt,yt,0]
)));

// Shape-preserving Hermite interpolation avoids kinks or overshoot at a reversal.
function pose(t, keys) {
  let i = 0;
  while (i+2 < keys.length && keys[i+1][0] < t) i++;
  const a = keys[i], b = keys[i+1], span = b[0]-a[0];
  const u = Math.max(0,Math.min(1,(t-a[0])/span));
  function tangent(k,j) {
    const prev = keys[k-1], next = keys[k+1];
    if (!prev || !next) return 0;
    const l = (keys[k][j]-prev[j])/(keys[k][0]-prev[0]);
    const r = (next[j]-keys[k][j])/(next[0]-keys[k][0]);
    return l*r > 0 ? span*2*l*r/(l+r) : 0;
  }
  return a.slice(1).map((x,j) => x+(b[j+1]-x)*u*u*(3-2*u)
    + u*(1-u)*((1-u)*tangent(i,j+1)-u*tangent(i+1,j+1)));
}

const edges = new Float32Array(20), depth = new Float32Array(15);
function petal(id,ribs,x,y,z=0,angle=0) {
  for (let i=0;i<5;i++) {
    edges.set(ribs.slice(i*7,i*7+4),4*i);
    depth.set(ribs.slice(i*7+4,i*7+7),3*i);
  }
  gl.uniform4fv(uniform.edges,edges);
  gl.uniform3fv(uniform.depth,depth);
  gl.uniform1i(uniform.count,illumination[id].length);
  gl.uniform4fv(uniform.lobes, lighting[id]);
  gl.uniform1i(uniform.part,id);
  gl.uniform3f(uniform.origin,x,y,z);
  gl.uniform1f(uniform.rotation,angle);
  gl.drawElements(gl.TRIANGLE_STRIP,indices.length,gl.UNSIGNED_SHORT,0);
}

function draw(seconds) {
  const phase = seconds*60 % 343;
  const t = Math.min(phase,345-phase);
  const [lift] = pose(t,[[0,140],[6,55],[12,0]]);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.uniform1f(uniform.opacity,1);
  gl.uniform1f(uniform.opening,(t-12)/160);
  Object.values(petals).forEach((keys,id) => petal(id,pose(t,keys),0,lift));

  // The inner whorl rotates on a shorter radius and emerges last.
  const [x,y,a] = pose(t,[[15,264,223,.4],[30,192,231,-.18],[42,278,206,.48],[60,229,151,.37],[85,181,95,.07],[172,240,85,.36]]);
  petal(6,[-1,0,1,0,0,0,0, -42,33,37,31,10,9,24, -56,93,47,85,5,14,27, -40,151,44,147,6,19,12, -10,237,34,242,14,1,14],x,y+lift,78,a);
  const [dx,dy,tilt] = pose(t,[[31,301,325,.1],[46,315,210,.37],[61,289,145,.69],[85,324,118,.48],[172,318,89,.37]]);
  petal(7,[-1,0,1,0,0,0,1, -39,30,21,18,8,13,24, -47,84,19,81,7,-2,16, -48,131,6,144,18,-12,21, -44,246,19,241,8,2,15],dx,dy+lift,116,tilt);
  const [bx,by,bend] = pose(t,[[41,370,317,.11],[60,354,128,.6],[86,387,48,.35],[172,383,-18,.12]]);
  petal(8,[-2,0,1,0,0,1,0, -32,33,26,24,2,4,19, -31,96,43,88,5,8,23, -64,162,38,154,6,-8,22, -99,301,27,292,1,8,11],bx,by+lift,62,bend);
  const [cx,cy,roll,pitch,yaw] = pose(t,[
    [40,326,334,-.5,.8,-.55], [53,312,244,-.17,.51,-.44],
    [64,347,212,.1,.34,-.31], [85,356,199,.31,.24,-.18],
    [172,370,201,.42,.19,.24]
  ]);
  gl.bindVertexArray(orchidMesh);
  gl.uniform1i(uniform.part,9);
  gl.uniform3f(uniform.origin,cx,cy+lift,228);
  gl.uniform1f(uniform.rotation,roll);
  gl.uniform2f(uniform.tilt,pitch,yaw);
  gl.drawElements(gl.TRIANGLES,orchidIndices.length,gl.UNSIGNED_SHORT,0);
  gl.bindVertexArray(null);
}

return draw;
}
