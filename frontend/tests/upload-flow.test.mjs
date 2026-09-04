import assert from "node:assert/strict";
import test from "node:test";
import {completeEvidenceUpload} from "../lib/upload-flow.ts";
import {requestsForView} from "../lib/workspace-load-plan.ts";

const record={id:1,filename:"calls.csv",source_type:"cdr",uploaded_at:"now",processing_status:"pending",structured_ready:1};

function flow(overrides={}){
 const calls={importing:[],uploaded:[],refreshes:0,stale:0,notices:[],errors:[]};
 return{calls,value:{
  upload:async()=>record,setImporting:value=>calls.importing.push(value),onUploaded:value=>calls.uploaded.push(value),
  refreshSources:async()=>{calls.refreshes++},markDerivedStale:()=>calls.stale++,notify:value=>calls.notices.push(value),reportError:value=>calls.errors.push(value),...overrides,
 }};
}

test("successful upload clears importing and refreshes only sources",async()=>{
 const{calls,value}=flow();const result=await completeEvidenceUpload(value);
 assert.equal(result,record);assert.deepEqual(calls.importing,[true,false]);assert.deepEqual(calls.uploaded,[record]);assert.equal(calls.refreshes,1);assert.equal(calls.stale,1);assert.deepEqual(calls.errors,[]);assert.match(calls.notices[0],/graph update available/);
});

test("failed upload clears importing and reports a handled error",async()=>{
 const{calls,value}=flow({upload:async()=>{throw new Error("upload unavailable")}});const result=await completeEvidenceUpload(value);
 assert.equal(result,null);assert.deepEqual(calls.importing,[true,false]);assert.deepEqual(calls.errors,["upload unavailable"]);assert.equal(calls.refreshes,0);
});

test("source refresh failure does not turn a successful upload into failure",async()=>{
 const{calls,value}=flow({refreshSources:async()=>{calls.refreshes++;throw new Error("refresh failed")}});const result=await completeEvidenceUpload(value);await new Promise(resolve=>setTimeout(resolve,0));
 assert.equal(result,record);assert.deepEqual(calls.importing,[true,false]);assert.deepEqual(calls.uploaded,[record]);assert.deepEqual(calls.errors,["refresh failed"]);
});

test("inactive expensive panels have no load requests",()=>{
 assert.deepEqual(requestsForView("overview"),[]);assert.deepEqual(requestsForView("sources"),["history"]);assert.ok(!requestsForView("timeline").includes("influence"));assert.ok(!requestsForView("review").includes("graph"));
});
