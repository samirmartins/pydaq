import JSZip from "jszip";

export function downloadText(filename: string, text: string, mime = "text/plain;charset=utf-8"): void {
  const blob = new Blob([text], { type: mime });
  triggerDownload(filename, blob);
}

export function downloadBase64(filename: string, base64: string, mime = "application/octet-stream"): void {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  triggerDownload(filename, new Blob([bytes], { type: mime }));
}

export function downloadDataUrl(filename: string, dataUrl: string): void {
  const a = document.createElement("a");
  a.href = dataUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

type DirectoryPicker = (options:{mode:"readwrite"})=>Promise<FileSystemDirectoryHandle>;
let lastFolderName = "", sequence = 1;
let destination: {folder:FileSystemDirectoryHandle; notify:(message:string)=>void}|undefined;

export function clearRecordingFolder():void { destination=undefined; }

export function recordingDestination(requested:string):string {
  if(destination)return destination.folder.name;
  const name=requested.trim();
  return name && name!=="Browser downloads" ? `Browser downloads (requested: ${name}; no folder selected)` : "Browser downloads";
}

export async function chooseRecordingFolder(notify:(message:string)=>void):Promise<string|undefined> {
  const picker=(window as Window & {showDirectoryPicker?:DirectoryPicker}).showDirectoryPicker;
  if(!picker){notify("Choose your destination through browser downloads.");return;}
  try {
    const folder=await picker.call(window,{mode:"readwrite"});
    destination={folder,notify};
    return folder.name;
  } catch(err) {
    if(!(err instanceof DOMException && err.name==="AbortError"))notify("Folder access unavailable. You can still use browser downloads.");
  }
}

export type ArchiveDelivery = "folder" | "download" | "folder-failed";

function recordingName(prefix: string): string {
  const now = new Date();
  const pad = (n:number) => String(n).padStart(2,"0");
  const date = [now.getFullYear(), now.getMonth()+1, now.getDate()].map(pad).join("-");
  const time = [now.getHours(), now.getMinutes(), now.getSeconds()].map(pad).join("-");
  return prefix+"_"+date+"_"+time+".zip";
}

export async function downloadZip(prefix: string, files: Record<string, string>): Promise<ArchiveDelivery> {
  const filename = recordingName(prefix);
  const zip = new JSZip();
  for (const [name, content] of Object.entries(files)) {
    zip.file(name, content);
  }
  const blob = await zip.generateAsync({ type: "blob" });
  const target=destination;
  if(target){
    try{
      // Write a fresh archive only; never open an existing session for replacement.
      sequence = filename === lastFolderName ? sequence+1 : 1;
      lastFolderName = filename;
      const name = sequence === 1 ? filename : filename.slice(0,-4)+"_"+String(sequence).padStart(2,"0")+".zip";
      let present=true;
      try{await target.folder.getFileHandle(name);}catch(err){
        if(!(err instanceof DOMException && err.name==="NotFoundError"))throw err;present=false;
      }
      if(present)throw new Error("Recording name already exists");
      const handle=await target.folder.getFileHandle(name,{create:true});
      const stream=await handle.createWritable();await stream.write(blob);await stream.close();
      return "folder";
    } catch {
      if (destination === target) destination = undefined;
      target.notify("Could not write the selected folder. A ZIP download was requested instead.");
    }
  }
  triggerDownload(filename, blob);
  return target ? "folder-failed" : "download";
}

function triggerDownload(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
