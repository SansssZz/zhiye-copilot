const {chromium}=require('playwright'),fs=require('fs'),crypto=require('crypto'),{spawn}=require('node:child_process'),assert=require('node:assert/strict')
;(async()=>{
const key=crypto.randomUUID(),url='http://127.0.0.1:18772'
const db=fs.mkdtempSync('data/record-')
const proc=spawn('.venv/bin/python',['app.py'],{env:{...process.env,KB_PATH:db,ADMIN_TOKEN:key,MEMBER_TOKEN:crypto.randomUUID(),KB_PORT:'18772',HF_HUB_OFFLINE:'1'},stdio:['ignore','ignore','inherit']})
let browser
try{
 for(let n=0;n<120;n++){if(proc.exitCode!==null)throw Error('startup');try{if((await fetch(url)).ok)break}catch{}await new Promise(r=>setTimeout(r,500))}
 browser=await chromium.launch({channel:'chrome'})
 const p=await browser.newPage({viewport:{width:1360,height:850}})
 p.setDefaultTimeout(100000)
 p.on('pageerror',e=>console.error(e))
 await p.goto(url+'/classic');await p.fill('#employee','A001');await p.fill('#password',fs.readFileSync(db+'/初始账号.txt','utf8').split('A001  ')[1].split('\n')[0]);await p.click('#connect button');await p.waitForSelector('#desk')
 let i=0
 async function shot(label){
 await p.evaluate(label=>{
 let d=document.getElementById('caption')
 if(!d){d=document.createElement('div');d.id='caption';document.body.append(d);d.style.cssText='position:fixed;bottom:0;left:0;right:0;background:#133c35;color:white;text-align:center;font-size:20px;padding:14px;z-index:5000'}
 d.textContent=label},label)
 await p.waitForTimeout(450)
 await p.screenshot({path:'data/frame'+(++i)+'.png'})
 }
 await p.fill('#q','新员工如何申请仓库访问权限？')
 await shot('01　输入业务问题，查询模拟研发制度')
 await p.click('#send');await p.waitForSelector('article');assert((await p.innerText('article')).includes('研发门户'))
 await p.locator('article details summary').first().click()
 await shot('02　核对回答引用的文档、版本与页码')
 await p.selectOption('#mode','smart')
 await p.fill('#q','工单 IT-102？各模式请求量？')
 await shot('03　一次查询工单和使用统计')
 await p.click('#send');await p.locator('article').nth(1).waitFor()
 assert((await p.locator('article').first().innerText()).includes('Verifier'))
 await shot('04　查看工具分工、核验路径与查询结果')
 await p.click('#reports');await p.waitForSelector('#results tr')
 await p.fill('#prompt','按模式统计请求量');await p.click('#go');await p.locator('#output button').waitFor()
 await shot('05　自然语言生成受控查询，保留指标口径和 SQL')
 await p.locator('#insights details').filter({hasText:'检索评测'}).locator('summary').click()
 await p.locator('#ranking tr').first().click()
 await p.locator('#ranking').evaluate(e=>e.scrollIntoView({block:'center'}))
 await shot('06　比较不同检索策略，检查未命中首位的问题')
 await p.click('#manage');await p.setInputFiles('#file','data/demo.pdf');await p.click('#import')
 await p.locator('.line').filter({hasText:'demo.pdf'}).first().waitFor()
 await p.locator('#library summary').first().click()
 await p.fill('#findMedia','Design Seats');await p.click('#locate')
 const item=p.locator('#regions details').filter({hasText:'表格'}).first()
 await item.locator('summary').click();await item.getByText('显示原图').click();await item.locator('img').waitFor()
 await item.evaluate(e=>e.scrollIntoView({block:'center'}))
 await shot('07　定位 PDF 表格，核对原图、坐标和结构化数据')
 console.log('PASS',i)
}finally{proc.kill('SIGTERM');if(browser)await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
