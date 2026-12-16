import { AlertTriangle, Check, FileImage, RefreshCw, Upload, X } from "lucide-react";
import { useRef, useState } from "react";

import { uploadAsset } from "../api";
import type { UploadResult } from "../types";
import { Button, IconButton } from "./Button";

type UploadStatus = "uploading" | "completed" | "error";

interface UploadTask {
  id: string;
  file: File;
  progress: number;
  status: UploadStatus;
  error: string;
  retryable: boolean;
}

interface AssetUploaderProps {
  purpose: "source" | "face_source";
  onUploaded: (result: UploadResult) => void;
}

const supportedTypes = new Set([
  "image/jpeg",
  "image/png",
  "image/webp",
  "image/gif",
  "video/mp4",
  "video/webm",
  "video/quicktime",
  "video/x-msvideo",
]);

export default function AssetUploader({ purpose, onUploaded }: AssetUploaderProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [tasks, setTasks] = useState<UploadTask[]>([]);
  const faceMode = purpose === "face_source";

  const updateTask = (id: string, change: Partial<UploadTask>) => {
    setTasks((current) => current.map((task) => task.id === id ? { ...task, ...change } : task));
  };

  const startUpload = async (task: UploadTask) => {
    updateTask(task.id, { status: "uploading", progress: 0, error: "" });
    try {
      const result = await uploadAsset(task.file, purpose, (progress) => updateTask(task.id, { progress }));
      updateTask(task.id, { status: "completed", progress: 100 });
      onUploaded(result);
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "上传失败";
      const localized = message === "Unsupported file type"
        ? "不支持此文件类型"
        : message.startsWith("File exceeds")
          ? "文件超过服务端大小限制"
          : message;
      updateTask(task.id, {
        status: "error",
        error: localized,
        retryable: !localized.includes("不支持") && !localized.includes("大小限制"),
      });
    }
  };

  const addFiles = (files: File[]) => {
    files.forEach((file) => {
      const task: UploadTask = { id: crypto.randomUUID(), file, progress: 0, status: "uploading", error: "", retryable: true };
      const invalidType = !supportedTypes.has(file.type) || (faceMode && !file.type.startsWith("image/"));
      if (invalidType || file.size > 50 * 1024 * 1024) {
        task.status = "error";
        task.error = invalidType ? "不支持此文件类型" : "文件超过 50 MB";
        task.retryable = false;
        setTasks((current) => [...current, task]);
        return;
      }
      setTasks((current) => [...current, task]);
      void startUpload(task);
    });
  };

  return (
    <div className="asset-uploader">
      <button
        className={`upload-dropzone ${dragging ? "is-dragging" : ""}`}
        type="button"
        onClick={() => inputRef.current?.click()}
        onDragEnter={(event) => { event.preventDefault(); setDragging(true); }}
        onDragOver={(event) => event.preventDefault()}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => { event.preventDefault(); setDragging(false); addFiles(Array.from(event.dataTransfer.files)); }}
      >
        <span><Upload size={20} /></span>
        <div><strong>{faceMode ? "添加人脸参考" : "添加源素材"}</strong><small>{faceMode ? "JPG、PNG、WebP · 可多选" : "图片、GIF、MP4、WebM · 可多选"}</small></div>
        <b>选择文件</b>
      </button>
      <input
        ref={inputRef}
        className="visually-hidden"
        type="file"
        multiple
        accept={faceMode ? "image/jpeg,image/png,image/webp" : "image/jpeg,image/png,image/webp,image/gif,video/mp4,video/webm,video/quicktime,video/x-msvideo,.avi"}
        onChange={(event) => { addFiles(Array.from(event.target.files || [])); event.target.value = ""; }}
      />
      {tasks.length > 0 && (
        <div className="upload-queue">
          {tasks.map((task) => (
            <div className={`upload-task is-${task.status}`} key={task.id}>
              <span className="upload-task-icon">{task.status === "completed" ? <Check size={16} /> : task.status === "error" ? <AlertTriangle size={16} /> : <FileImage size={16} />}</span>
              <div className="upload-task-copy"><strong>{task.file.name}</strong><small>{task.status === "completed" ? (faceMode ? "检测完成" : "上传完成") : task.status === "error" ? task.error : `上传中 ${task.progress}%`}</small>{task.status === "uploading" && <span className="upload-progress"><i style={{ width: `${task.progress}%` }} /></span>}</div>
              {task.status === "error" && task.retryable && <Button size="compact" onClick={() => void startUpload(task)}><RefreshCw size={14} />重试</Button>}
              <IconButton size="small" label="移除记录" onClick={() => setTasks((current) => current.filter((item) => item.id !== task.id))}><X size={15} /></IconButton>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
