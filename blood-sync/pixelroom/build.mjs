import {build} from 'esbuild'
import {mkdirSync,copyFileSync,readFileSync,writeFileSync,readdirSync,rmSync} from 'node:fs'
import {gzipSync,brotliCompressSync} from 'node:zlib'
import ts from 'typescript'
const config={bundle:true,minify:true,format:'esm',target:'es2022',legalComments:'none',conditions:['production','module']}
rmSync('dist',{recursive:true,force:true})
mkdirSync('dist',{recursive:true})
copyFileSync('index.html','dist/index.html')
copyFileSync('node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2','dist/inter.woff2')
await build({...config,entryPoints:['../browser/src/index.ts'],outfile:'../browser/dist/index.js'})
await build({...config,entryPoints:['../browser/src/react.ts'],outfile:'../browser/dist/react.js',external:['react']})
const declarations=ts.createProgram(['../browser/src/index.ts','../browser/src/react.ts'],{
  target:ts.ScriptTarget.ES2022,
  moduleResolution:ts.ModuleResolutionKind.Bundler,
  module:ts.ModuleKind.ESNext,
  strict:true,
  skipLibCheck:true,
  typeRoots:['./node_modules/@types'],
  declaration:true,
  emitDeclarationOnly:true,
  noEmitOnError:true,
  outDir:'../browser/dist',
})
const {emitSkipped,diagnostics}=declarations.emit()
if(emitSkipped) throw Error(diagnostics.map(diagnostic=>ts.flattenDiagnosticMessageText(diagnostic.messageText,'\n')).join('\n'))
await build({...config,entryPoints:['src/main.tsx'],external:['/inter.woff2'],outfile:'dist/app.js',jsx:'automatic',nodePaths:['./node_modules'],define:{'process.env.NODE_ENV':'"production"'}})
copyFileSync('studio.html','dist/studio.html')
await build({...config,entryPoints:['src/studio.tsx'],external:['/inter.woff2'],outdir:'dist',splitting:true,jsx:'automatic',nodePaths:['./node_modules'],define:{'process.env.NODE_ENV':'"production"'}})
copyFileSync('pulse.html','dist/pulse.html')
await build({...config,entryPoints:['src/pulse.ts'],external:['/inter.woff2'],outfile:'dist/pulse.js'})
for(const name of readdirSync('dist')) if(/\.(js|css)$/.test(name)){
  const data=readFileSync(`dist/${name}`)
  writeFileSync(`dist/${name}.gz`,gzipSync(data,{level:9}))
  writeFileSync(`dist/${name}.br`,brotliCompressSync(data))
}
const sizes={}
for(const path of ['../browser/dist/index.js','../browser/dist/react.js','dist/app.js','dist/app.css','dist/studio.js','dist/studio.css','dist/pulse.js','dist/pulse.css','dist/index.html','dist/inter.woff2']){
  const data=readFileSync(path)
  sizes[path]={raw:data.length,gzip:gzipSync(data,{level:9}).length,brotli:brotliCompressSync(data).length}
}
console.table(sizes)
writeFileSync('sizes.json',JSON.stringify(sizes,null,2))
