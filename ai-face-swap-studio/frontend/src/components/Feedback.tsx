import { AlertTriangle } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "./Button";

interface EmptyStateProps {
  icon: LucideIcon;
  title: string;
  description?: string;
  action?: ReactNode;
  compact?: boolean;
  className?: string;
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  compact = false,
  className = "",
}: EmptyStateProps) {
  return (
    <div className={`state-panel state-empty ${compact ? "is-compact" : ""} ${className}`}>
      <span className="state-icon"><Icon size={compact ? 22 : 27} /></span>
      <strong>{title}</strong>
      {description && <p>{description}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state-panel state-error is-compact" role="alert">
      <span className="state-icon"><AlertTriangle size={22} /></span>
      <div><strong>加载失败</strong><p>{message}</p></div>
      {onRetry && <Button size="compact" onClick={onRetry}>重试</Button>}
    </div>
  );
}

export function Skeleton({ className = "" }: { className?: string }) {
  return <span className={`skeleton ${className}`} aria-hidden="true" />;
}

export function LoadingState({ rows = 3 }: { rows?: number }) {
  return (
    <div className="loading-state" aria-label="加载中" aria-busy="true">
      {Array.from({ length: rows }, (_, index) => (
        <div className="loading-row" key={index}>
          <Skeleton className="skeleton-square" />
          <div><Skeleton className="skeleton-line wide" /><Skeleton className="skeleton-line" /></div>
        </div>
      ))}
    </div>
  );
}

