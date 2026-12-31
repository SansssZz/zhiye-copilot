import {useEffect, useState, useRef} from "react";
import {createRoot} from "react-dom/client";

const repo="https://github.com/SansssZz/zhiye-copilot";
const samples=["仓库访问由谁审批？","帮我申请昨天补卡","我的申请"];
const examples=[
  {route:"knowledge",text:"新员工通过研发门户提交仓库访问申请，填写仓库名称、访问理由和所需权限，由仓库负责人审批。",sources:["仓库访问.md · v1"]},
  {route:"prepare",text:"请补充补卡原因，例如“地铁延误”。"},
  {route:"records",text:"尚无申请。"}
];
const routes:Record<string,string>={knowledge:"制度检索",prepare:"补充与核验",submit:"确认提交",cancel:"取消草稿",records:"个人记录"};
type Reply={text:string; sources?:string[];confirm?:string;route:string}
type Entry={q:string;res:Reply}
type Mode="checking"|"offline"|"preview"|"local"|"demo"
const onDevice=["localhost","127.0.0.1"].includes(location.hostname)
function App(){
 const [mode,setMode]=useState<Mode>(onDevice?"checking":"demo")
 const [messages,setMessages]=useState<Entry[]>([])
 const [input,setInput]=useState("")
 const [busy,setBusy]=useState(false)
 const end=useRef<HTMLDivElement>(null)
 const demo=mode==="demo"
 useEffect(()=>{if(onDevice)fetch("/api/info").then(r=>r.json()).then(r=>setMode(r.local?"local":"preview")).catch(()=>setMode("offline"))},[])
 useEffect(()=>{if(messages.length||busy)end.current?.scrollIntoView({block:"nearest"})},[messages,busy])
 async function send(q:string,confirm=""){
   if(!q.trim()||busy)return
   if(demo){const res=examples[samples.indexOf(q)];if(res)setMessages([{q,res}]);return}
   setBusy(true)
   try{
     const r=await fetch("/api/chat",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text:q,confirm})})
     if(!r.ok)throw Error()
     const res:Reply=await r.json()
     setMessages(prev=>[...prev,{q,res}]);setInput("")
   }catch{
     setMessages(prev=>[...prev,{q,res:{text:"连接中断。请检查本地服务，提交前先查询我的申请。",route:"异常"}}])
   }finally{setBusy(false)}
 }
 return <main>
 <header><strong><i>知</i>知页 <small>Copilot</small></strong><a href={repo}>GitHub ↗</a></header>
 <section className="intro"><div className="eyebrow">V39.1　 /　 { {checking:"正在连接",offline:"服务未连接",demo:"交互示例",local:"本地 Qwen · 混合检索",preview:"BM25 · 原文检索"}[mode]}</div>
 <h1>今天想办什么事？</h1>
 <p>{demo?"选择下方示例查看交互。此页使用固定样例，不连接模型，不收集输入。":"用模拟制度查条款，或试着办一笔单日申请。请勿输入真实个人信息。"}</p>
 </section>
 <nav>{samples.map((q,i)=><button key={q} disabled={busy} onClick={()=>send(q)}><span>0{i+1}　{["制度问答","补卡申请","记录查询"][i]} ↗</span>{q}</button>)}</nav>
 <section className="chat" aria-live="polite">
 {messages.map(({q,res},i)=><article key={i}><div className="question">{q}</div><div className="label">知页　/　{routes[res.route]||res.route}</div>
 <div className="answer">{res.text}</div>{res.sources?.map(s=><small className="src" key={s}>{s}</small>)}
 {res.confirm&&i===messages.length-1&&<div className="actions"><button disabled={busy} onClick={()=>send("确认提交",res.confirm)}>确认提交</button><button disabled={busy} onClick={()=>send("取消")}>取消</button></div>}</article>)}
 {busy&&<p>正在处理…</p>}<div ref={end}/></section>
 {demo?<aside><b>体验多轮对话与模拟申请</b><p>此页只展示三个固定示例。下载轻量版即可在本机输入问题、修改草稿并确认提交。</p>
 <div className="downloads">
 <a href="./tour.mp4">播放中文解说版（1 分 29 秒）</a>
 <a href={repo+"/releases/download/v39.1/Zhiye-Windows-x64-v39.1.zip"}>下载 Windows x64 版</a>
 <a href={repo+"#本地启动"}>源码启动指南 ↗</a>
 </div></aside>:
 <form onSubmit={e=>{e.preventDefault();send(input)}}><input aria-label="问题或申请" disabled={busy} maxLength={320} placeholder="例如，帮我申请明天年假" value={input} onChange={e=>setInput(e.target.value)}/><button disabled={busy||!input.trim()}>发送 ↑</button></form>}
 <footer>{demo?"模拟数据 · 示例页面":"单机演示 · 仅支持单日年假和补卡 · 草稿 15 分钟后过期"}<a href={repo+"/blob/main/docs/learning.md"}>学习笔记 ↗</a></footer>
 </main>
}
createRoot(document.getElementById("root")!).render(<App/>)
