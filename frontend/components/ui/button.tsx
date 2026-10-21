import { forwardRef, type ComponentPropsWithoutRef } from "react";

type ButtonProps = ComponentPropsWithoutRef<"button"> & {
  variant?: "capture" | "primary" | "secondary" | "quiet" | "danger";
  size?: "md" | "lg" | "icon";
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", className = "", type = "button", ...props },
  ref,
) {
  return (
    <button
      {...props}
      ref={ref}
      type={type}
      className={`ui-button ui-button-${variant} ui-button-${size}${size === "icon" ? " glass" : ""} ${className}`}
    />
  );
});
