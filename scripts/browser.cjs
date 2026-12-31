const {chromium}=require('playwright');
const assert=require("node:assert/strict");
const {spawn}=require('node:child_process');
const fs=require('node:fs'), os=require('node:os'), path=require('node:path');
(async()=>{
 const data=fs.mkdtempSync(path.join(os.tmpdir(),'zycore-'));
 const python=process.env.PYTHON || (process.platform==='win32'?'.venv/Scripts/python.exe':'.venv/bin/python');
 const server=spawn(python,['app.py'],{env:{...process.env,ZHIYE_DATA:data,ZHIYE_PORT:'18767',ZHIYE_LOCAL:'0'},stdio:['ignore','ignore','inherit']});
 let browser;
 try{
  const url='http://127.0.0.1:18767';
  for(let i=0;i<45;i++){if(server.exitCode!==null)throw Error('port busy'); try{if((await fetch(url+'/api/info')).ok)break}catch{}await new Promise(r=>setTimeout(r,400))}
  browser=await chromium.launch({channel:"chrome"});
  for(const width of [1152,390]){
   const page=await browser.newPage({viewport:{width,height:850}});
   page.setDefaultTimeout(15000);
   await page.goto(url);
   await page.getByText(/BM25/).waitFor();
   await page.locator('nav button').nth(0).click();
   await page.locator("article").filter({hasText:"仓库负责人"}).waitFor();
   if(process.env.SCREEN_DIR)await page.screenshot({path:path.join(process.env.SCREEN_DIR,'core-'+width+'.png')});
   await page.locator('nav button').nth(1).click();
   await page.getByText(/请补充补卡/).waitFor();
   await page.locator('input').fill('地铁延误');
   await page.locator('input').press('Enter');
   await page.locator('.actions button').first().click();
   await page.getByText(/已提交模拟/).waitFor();
   await page.reload();
   await page.locator('nav button').nth(2).click();
   await page.locator('article').filter({hasText:"地铁延误"}).waitFor();
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   console.log('PASS',width,'RAG / prepare / MCP / confirm / reload / SQLite / layout');
   await page.close();
  }
  const demo=await browser.newPage();
  await demo.goto(require('node:url').pathToFileURL(path.resolve('site/index.html')).href);
  await demo.locator('nav button').first().click();
  await demo.getByText(/仓库负责人/).waitFor();
  assert.equal(await demo.locator('form').count(),0);
  console.log('PASS static samples');
 }finally{if(browser)await browser.close();server.kill('SIGTERM')}
})().catch(e=>{console.error(e);process.exitCode=1})
