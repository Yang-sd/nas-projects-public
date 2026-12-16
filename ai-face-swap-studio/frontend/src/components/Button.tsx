import { LoaderCircle } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";
type ButtonSize = "normal" | "compact";

export function buttonClassName(
  variant: ButtonVariant = "secondary",
  size: ButtonSize = "normal",
  className = "",
) {
  return ["button", `button-${variant}`, size === "compact" ? "compact" : "", className]
    .filter(Boolean)
    .join(" ");
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
}

export function Button({
  variant = "secondary",
  size = "normal",
  loading = false,
  className = "",
  disabled,
  children,
  ...props
}: ButtonProps) {
  return (
    <button
      className={buttonClassName(variant, size, className)}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading && <LoaderCircle className="spin" size={16} />}
      {children}
    </button>
  );
}

interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  size?: "normal" | "small";
  active?: boolean;
  children: ReactNode;
}

export function IconButton({
  label,
  size = "normal",
  active = false,
  className = "",
  children,
  ...props
}: IconButtonProps) {
  return (
    <button
      className={`icon-button ${size === "small" ? "icon-button-small" : ""} ${active ? "is-active" : ""} ${className}`}
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={active || undefined}
      {...props}
    >
      {children}
    </button>
  );
}

