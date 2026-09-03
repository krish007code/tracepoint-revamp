import assert from "node:assert/strict";
import test from "node:test";
import{edgeVisual,mapFlow,stableTopologyLayout}from"../lib/graph.ts";

const graph={nodes:[{id:1,node_kind:"entity",type:"person",value:"A"},{id:2,node_kind:"entity",type:"phone",value:"B"},{id:"event-1",node_kind:"event",type:"event",value:"Call",event_type:"call"}],edges:[{id:"relation-1",relation_id:1,source:"1",target:"2",predicate:"uses",confidence:.8,review_status:"confirmed",information_status:"reviewed",evidence:[]},{id:"prediction-1",source:"2",target:"1",predicate:"associated_with",confidence:.4,review_status:"unreviewed",information_status:"predicted",evidence:[]},{id:"participant-1",source:"1",target:"event-1",predicate:"participant_in",confidence:.9,review_status:"unreviewed",information_status:"observed",evidence:[]}],truncated:false,filters:{}};

test("edge styles distinguish confirmed, co-mention, predicted, and rejected",()=>{
 assert.equal(edgeVisual(graph.edges[0]).strokeWidth,2.4);
 assert.equal(edgeVisual(graph.edges[1]).strokeDasharray,"8 6");
 assert.equal(edgeVisual({...graph.edges[1],predicate:"mentioned_with",information_status:"observed"}).strokeDasharray,"2 6");
 assert.equal(edgeVisual({...graph.edges[1],review_status:"rejected"}).stroke,"#ef4444");
});

test("topology layout and React Flow mapping are deterministic and directed",()=>{
 const first=stableTopologyLayout(graph),second=stableTopologyLayout(graph);assert.deepEqual([...first],[...second]);
 const mapped=mapFlow(graph);assert.equal(mapped.nodes.find(n=>n.id==="event-1").type,"event");assert.equal(mapped.edges[0].source,"1");assert.equal(mapped.edges[0].target,"2");assert.ok(mapped.edges[0].markerEnd);
});
