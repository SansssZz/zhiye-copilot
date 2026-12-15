// Requires Node.js, Playwright and local Chrome. Uses a disposable database.
const {chromium}=require('playwright'), fs=require('fs'),os=require('os'),path=require('path'),crypto=require('crypto'),{spawn}=require('child_process'),assert=require('node:assert/strict');
(async()=>{
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'zhiye-')), key=crypto.randomUUID(),url='http://127.0.0.1:18779';
const proc=spawn('.venv/bin/python',['app.py'],{stdio:['ignore','ignore','inherit'],env:{...process.env,KB_WARMUP:'1',KB_PORT:'18779',KB_PATH:dir,HF_HUB_OFFLINE:'1',ADMIN_TOKEN:key,MEMBER_TOKEN:crypto.randomUUID()}});
let browser
try{
for(let i=0;i<90;i++){if(proc.exitCode!==null)throw Error('start');try{if((await fetch(url)).ok)break}catch{}await new Promise(r=>setTimeout(r,500))}
browser=await chromium.launch({channel:'chrome',headless:true});
const p=await browser.newPage({viewport:{width:1280,height:890}});p.setDefaultTimeout(90000)
p.on('pageerror',e=>console.error(e.message))
await p.goto(url+'/classic');await p.fill('#employee','A001');await p.fill('#password',fs.readFileSync(dir+'/初始账号.txt','utf8').split('A001  ')[1].split('\n')[0]);await p.click('#connect button');await p.waitForSelector('#desk');
const ask=async(q,expected)=>{let n=await p.locator('article').count();await p.fill('#q',q);await p.click('#send');await p.waitForFunction(n=>document.querySelectorAll('article').length>n,n);const t=await p.locator('article').first().innerText();console.log(t.slice(0,150));assert(t.includes(expected))}
assert.equal(await p.locator('#mode option').count(),3)
await ask('你好','知页')
await ask('我想看上个月的工资单','薪资系统')
await ask('记住简洁回答','已保存')
await p.click('#reset')
await ask('查看记忆','简洁回答')
await ask('清除记忆','已清除')
await ask('新员工如何申请仓库访问权限？','研发门户')
await p.screenshot({path:'data/browser.png'})
await ask('新员工如何申请仓库访问权限？','缓存回复')
await ask('工单 IT-101','不可访问');await ask('工单 IT-102','已完成');await ask('进度呢','已完成')
await p.getByRole('button',{name:'有帮助',exact:true}).first().click()
await p.waitForSelector('#notice:not(:empty)')
await p.click('#reports');await p.waitForSelector('#results tr');await p.locator('#chatCases tr').first().waitFor({state:'attached'})
assert((await p.locator('#popular').innerText()).includes('仓库访问'))
assert((await p.locator('#results').innerText()).includes('1 / 1'))
assert((await p.locator('#engine').innerText())===(process.env.KB_MYSQL_ROOT?'MySQL':'SQLite'))
await p.fill('#prompt','按模式统计请求量')
await p.click('#go')
await p.locator('#output button').waitFor()
assert((await p.locator('#output').innerText()).includes('2 次'))
if(process.env.KB_REDIS){
 await p.click('#warehouse')
 await p.locator('#batchResult table').waitFor({timeout:175000})
 assert((await p.locator('#batchResult').innerText()).includes('有效 2 条'))
}
await p.screenshot({path:'data/suite.png',fullPage:true})
await p.click('#manage')
p.on('dialog',dialog=>dialog.accept())
for(const v of [1,2]){
await p.setInputFiles('#file',{name:'smoke.md',mimeType:'text/markdown',buffer:Buffer.from('测试文档版本'+v)})
await p.click('#import');await p.locator('.line').filter({hasText:'smoke.md'}).filter({hasText:'v'+v}).first().waitFor()
}
await p.check('#archive')
await p.locator('.line').filter({hasText:'smoke.md'}).filter({hasText:'v1'}).getByRole('button').click()
await p.locator('.line').filter({hasText:'smoke.md'}).filter({hasText:'v3'}).waitFor()
await p.setViewportSize({width:390,height:844});for(const id of ['manage','talk','reports']){await p.click('#'+id);assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))}
console.log('PASS')
}finally{if(browser)await browser.close();proc.kill('SIGTERM');await new Promise(resolve=>proc.exitCode!==null?resolve():proc.once('close',resolve));fs.rmSync(dir,{recursive:true,force:true})}
})().catch(e=>{console.error(e);process.exitCode=1})
