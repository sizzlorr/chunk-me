import { Loader2, UploadCloud } from "lucide-react";
import { useRef, useState, type ChangeEvent, type DragEvent } from "react";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".pdf", ".md", ".txt"];

interface UploadDropzoneProps {
  uploading: boolean;
  onUpload: (file: File) => void;
}

export function UploadDropzone({ uploading, onUpload }: UploadDropzoneProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  function validateAndDispatch(file: File | undefined) {
    if (!file) {
      return;
    }
    const lowerName = file.name.toLowerCase();
    const hasAllowedExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    if (!hasAllowedExt) {
      setLocalError("Unsupported file type. Upload a .pdf, .md, or .txt file.");
      return;
    }
    if (file.size === 0) {
      setLocalError("Cannot upload an empty file.");
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setLocalError("File exceeds the 10 MB upload limit.");
      return;
    }
    setLocalError(null);
    onUpload(file);
  }

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    validateAndDispatch(event.target.files?.[0]);
    event.target.value = "";
  }

  function handleDrop(event: DragEvent<HTMLButtonElement>) {
    event.preventDefault();
    setDragging(false);
    if (!uploading) {
      validateAndDispatch(event.dataTransfer.files[0]);
    }
  }

  return (
    <div className="space-y-2">
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,.md,.txt"
        onChange={handleChange}
        className="hidden"
      />
      <button
        type="button"
        disabled={uploading}
        onClick={() => inputRef.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        className={`flex w-full flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed px-3 py-4 text-center transition ${
          dragging
            ? "border-cyan-400 bg-cyan-950/40 text-cyan-200"
            : "border-slate-700 bg-slate-900/40 text-slate-300 hover:border-slate-500 hover:bg-slate-900/80"
        } disabled:cursor-wait disabled:opacity-70`}
      >
        {uploading ? (
          <>
            <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
            <span className="text-xs font-medium text-cyan-200">
              Parsing &amp; running Profiler Agent...
            </span>
          </>
        ) : (
          <>
            <UploadCloud className="h-5 w-5 text-cyan-400" />
            <span className="text-xs font-medium">Drop PDF, Markdown, or TXT</span>
            <span className="text-[11px] text-slate-500">Digital text up to 10 MB</span>
          </>
        )}
      </button>

      {localError && (
        <p className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-2.5 py-1.5 text-xs text-rose-200">
          {localError}
        </p>
      )}
    </div>
  );
}
