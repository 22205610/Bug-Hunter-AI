/**
 * A stand-in for next/navigation. In a test file:
 *   vi.mock("next/navigation", () => import("@/test/navigation"));
 * then set `navigation.pathname` / `.search` / `.params` and check `navigation.replace` / `.push`.
 */
import { vi } from "vitest";

export const navigation = {
  pathname: "/",
  search: "",
  params: {} as Record<string, string>,
  replace: vi.fn(),
  push: vi.fn(),
  reset() {
    this.pathname = "/";
    this.search = "";
    this.params = {};
    this.replace.mockReset();
    this.push.mockReset();
  },
};

export const useRouter = () => ({
  replace: navigation.replace,
  push: navigation.push,
  back: vi.fn(),
  forward: vi.fn(),
  refresh: vi.fn(),
  prefetch: vi.fn(),
});
export const usePathname = () => navigation.pathname;
export const useSearchParams = () => new URLSearchParams(navigation.search);
export const useParams = () => navigation.params;
