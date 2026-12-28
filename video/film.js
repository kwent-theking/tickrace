// node film.js film OUT.mp4 SOUND.wav | node film.js still SECONDS... | node film.js length
// Serves this folder, which video/make.py has filled. CHROME: the browser to use, if playwright has none of its own.
const need=()=>{try{return require('playwright-core')}catch{return require('playwright')}};
const {chromium}=need(),fs=require('fs'),http=require('http'),path=require('path'),{spawn}=require('child_process');
(async()=>{const srv=http.createServer((q,r)=>fs.readFile(path.join(__dirname,decodeURI(q.url.split('?')[0])),(e,b)=>{r.writeHead(e?404:200,{'content-type':q.url.endsWith('html')?'text/html':q.url.endsWith('png')?'image/png':'image/jpeg'});r.end(b)})).listen(0);
const u=`http://127.0.0.1:${srv.address().port}/video.html`,data=Object.assign(JSON.parse(fs.readFileSync(__dirname+"/data.json")),{fps:60}),b=await chromium.launch(process.env.CHROME?{executablePath:process.env.CHROME}:{});
const open=async()=>{const p=await b.newPage({viewport:{width:2560,height:1440}});p.on('pageerror',e=>console.log('ERR',e.message));await p.goto(u);return[p,await p.evaluate(d=>setup(d),data)]};
const a=process.argv.slice(2),grab=async(p,n)=>Buffer.from((await p.evaluate(n=>shot(n),n)).split(',')[1],'base64');
const run=args=>new Promise((r,j)=>spawn('ffmpeg',['-v','error','-y',...args],{stdio:'inherit'}).on('close',c=>c?j(Error('ffmpeg')):r()));
if(a[0]=='length')console.log((await open())[1]);
else if(a[0]=='still'){const[p,d]=await open();console.log('length',d);for(const s of a.slice(1))fs.writeFileSync(`${__dirname}/still-${s}.jpg`,await grab(p,Math.round(s*data.fps)))}
else{a.shift();const K=3,ps=await Promise.all([...Array(K)].map(open)),N=Math.round(ps[0][1]*data.fps),seg=Math.ceil(N/K);
 await Promise.all(ps.map(async([p],k)=>{const f=spawn('ffmpeg',['-v','error','-y','-f','image2pipe','-c:v','mjpeg','-r',data.fps,'-i','-','-vf','scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p','-c:v','libx264','-preset','medium','-crf','20','-profile:v','high','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-g',2*data.fps,'-threads','2',`${a[0]}.${k}.mp4`],{stdio:['pipe','inherit','inherit']});
  for(let n=k*seg;n<Math.min(N,(k+1)*seg);n++)if(!f.stdin.write(await grab(p,n)))await new Promise(r=>f.stdin.once('drain',r));
  f.stdin.end();await new Promise(r=>f.on('close',r))}));
 fs.writeFileSync(a[0]+'.txt',ps.map((_,k)=>`file '${path.resolve(a[0])}.${k}.mp4'`).join('\n'));
 await run(['-f','concat','-safe','0','-i',a[0]+'.txt','-i',a[1],'-map','0:v','-map','1:a','-c:v','copy','-c:a','aac','-b:a','256k','-shortest','-movflags','+faststart',a[0]])}
await b.close();srv.close()})();
