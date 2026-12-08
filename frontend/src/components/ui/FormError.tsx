import { Icon } from "./Icon";

/** A form-level error, announced as soon as it appears. Renders nothing without a message. */
export function FormError({ message }: { message?: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="notice-error flex animate-slide-up items-start gap-2">
      <Icon name="alert" className="mt-0.5 size-4 text-red-600" />
      <span>{message}</span>
    </p>
  );
}
