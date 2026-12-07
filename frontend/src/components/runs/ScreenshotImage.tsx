"use client";

import { useState } from "react";

/**
 * A screenshot from the API (sent with the session cookie, so a plain `img`). Shows a note
 * instead when it cannot be loaded, for example after the run's screenshots were deleted.
 */
export function ScreenshotImage({ id, alt, baseUrl }: { id: string; alt: string; baseUrl: string }) {
  const [failed, setFailed] = useState<string | null>(null);
  if (failed === id) {
    return (
      <div className="flex aspect-video items-center justify-center rounded-md border border-dashed border-zinc-300 text-sm text-zinc-600">
        Screenshot unavailable
      </div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- served by the API with the session cookie
    <img
      key={id}
      src={`${baseUrl}/api/screenshots/${id}`}
      alt={alt}
      className="w-full rounded-md border border-zinc-200"
      onError={() => setFailed(id)}
    />
  );
}
