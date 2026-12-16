import { cloneElement, isValidElement, useId } from "react";
import type { InputHTMLAttributes, ReactElement, ReactNode, SelectHTMLAttributes } from "react";

interface FieldProps {
  label: string;
  htmlFor?: string;
  hint?: string;
  error?: string;
  wide?: boolean;
  children: ReactNode;
}

export function Field({ label, htmlFor, hint, error, wide = false, children }: FieldProps) {
  const generatedId = useId();
  const child = isValidElement(children) ? children as ReactElement<{
    id?: string;
    "aria-describedby"?: string;
    "aria-invalid"?: boolean;
  }> : null;
  const controlId = htmlFor || child?.props.id || `field-${generatedId}`;
  const descriptionId = error || hint ? `${controlId}-${error ? "error" : "hint"}` : undefined;
  const control = child ? cloneElement(child, {
    id: child.props.id || controlId,
    "aria-describedby": [child.props["aria-describedby"], descriptionId].filter(Boolean).join(" ") || undefined,
    "aria-invalid": error ? true : child.props["aria-invalid"],
  }) : children;
  return (
    <div className={`field ${wide ? "wide-field" : ""}`}>
      <label className="field-label" htmlFor={controlId}>{label}</label>
      {control}
      {error ? <span className="field-error" id={descriptionId}>{error}</span> : hint ? <span className="field-hint" id={descriptionId}>{hint}</span> : null}
    </div>
  );
}

export function TextInput({ className = "", ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={`text-input ${className}`} {...props} />;
}

export function SelectInput({ className = "", children, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={`select-input ${className}`} {...props}>
      {children}
    </select>
  );
}
