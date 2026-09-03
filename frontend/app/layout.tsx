import type { Metadata } from "next";
import "@xyflow/react/dist/style.css";
import "./globals.css";
import "./retry.css";

export const metadata: Metadata = { title: "Trace Point", description: "Offline criminal network analysis" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
