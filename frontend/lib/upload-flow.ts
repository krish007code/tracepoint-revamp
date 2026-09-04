import type {DocumentRecord} from "./types";

type UploadFlow = {
 upload: () => Promise<DocumentRecord>;
 setImporting: (value: boolean) => void;
 onUploaded: (record: DocumentRecord) => void;
 refreshSources: () => Promise<void>;
 markDerivedStale: () => void;
 notify: (message: string) => void;
 reportError: (message: string) => void;
};

const errorMessage = (reason: unknown, fallback: string) =>
 reason instanceof Error ? reason.message : fallback;

export async function completeEvidenceUpload(flow: UploadFlow): Promise<DocumentRecord | null> {
 flow.setImporting(true);
 try {
  const record = await flow.upload();
  flow.onUploaded(record);
  flow.markDerivedStale();
  flow.notify("Evidence imported — graph update available");
  void flow.refreshSources().catch((reason) =>
   flow.reportError(errorMessage(reason, "Evidence was imported, but the source list could not be refreshed."))
  );
  return record;
 } catch (reason) {
  flow.reportError(errorMessage(reason, "Import failed."));
  return null;
 } finally {
  flow.setImporting(false);
 }
}
