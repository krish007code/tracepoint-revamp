export type WorkspaceView="overview"|"map"|"sources"|"review"|"timeline"|"influence";
export type WorkspaceRequest="graph"|"history"|"review"|"timeline"|"influence";

export function requestsForView(view:WorkspaceView):WorkspaceRequest[]{
 if(view==="map")return["graph"];
 if(view==="sources")return["history"];
 if(view==="review")return["review"];
 if(view==="timeline")return["timeline"];
 if(view==="influence")return["influence"];
 return[];
}
