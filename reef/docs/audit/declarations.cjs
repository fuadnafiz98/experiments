// Extract method parameters and nested API declarations, including union literals.
const ts = require('typescript');
const fs = require('fs');
const path = require('path');
const root = path.dirname(require.resolve('@turbopuffer/turbopuffer'));
const seen = new Set();
const clean = v => (v || '').replace(/\/\*[\s\S]*?\*\//g,'').replace(/\s+/g,' ').trim();
for (const name of ['client','resources/namespaces','resources/top-level','resources/custom','internal/custom/vectors','internal/request-options','core/api-promise','core/pagination','core/uploads','core/error','core/resource']) {
 const file = name+'.d.ts';
 const src=ts.createSourceFile(file,fs.readFileSync(path.join(root,file),'utf8'),ts.ScriptTarget.Latest,true);
 function walk(node,owner){
  const mods = node.modifiers || [];
  if(mods.some(m=>[ts.SyntaxKind.PrivateKeyword,ts.SyntaxKind.ProtectedKeyword].includes(m.kind))) return;
  const n = node.name?.getText(src) || (ts.isConstructorDeclaration(node)?'constructor':'');
  if(n.startsWith('_') || n.startsWith('#'))return;
  const fullname=[owner,n].filter(Boolean).join('.');
  function emit(kind,key,value){
   const rec=JSON.stringify(['ts',file,src.getLineAndCharacterOfPosition(node.getStart(src)).line+1,kind,key,clean(value) || '-']);
   if(!seen.has(rec))console.log(rec);
   seen.add(rec);
  }
  if(ts.isMethodDeclaration(node)||ts.isMethodSignature(node)||ts.isFunctionDeclaration(node)||ts.isConstructorDeclaration(node)){
   emit('method',fullname,node.type?.getText(src));
   for (const p of node.parameters) emit('parameter',fullname+'.'+p.name.getText(src),p.type?.getText(src));
  } else if(ts.isPropertyDeclaration(node)||ts.isPropertySignature(node))emit('field',fullname,node.type?.getText(src));
  else if(ts.isTypeAliasDeclaration(node))emit('alias',fullname,node.type.getText(src));
  else if(ts.isLiteralTypeNode(node))emit('literal',owner,node.getText(src));
  const child=ts.isClassDeclaration(node)||ts.isInterfaceDeclaration(node)||ts.isModuleDeclaration(node)||ts.isTypeAliasDeclaration(node)||ts.isPropertySignature(node)||ts.isParameter(node)||ts.isMethodDeclaration(node);
  ts.forEachChild(node,c=>walk(c,child?fullname:owner));
 }
 walk(src,'');
}
