import type {Metadata} from "next";
import "@xyflow/react/dist/style.css";
import "./globals.css";

export const metadata:Metadata={title:"Trace Point — Evidence Workspace",description:"Offline, source-grounded evidence analysis with reviewable relationships, events, and unusual-activity alerts."};
export default function RootLayout({children}:Readonly<{children:React.ReactNode}>){return <html lang="en"><body>{children}</body></html>}
