import { describe, expect, it } from "vitest";

import { ApiError } from "./api/client";
import { URL_MESSAGE, loginErrors, projectErrorMessage, projectErrors, urlError } from "./projects";

describe("urlError (the API's rule, before sending)", () => {
  it.each([
    ["https://shop.example.com", undefined],
    ["http://localhost:8080/shop", undefined],
    ["  https://shop.example.com  ", undefined],
    ["HTTPS://Shop.Example.com", undefined],
    ["", "Enter the site's URL."],
    ["ftp://x", URL_MESSAGE],
    ["not a url", URL_MESSAGE],
    ["javascript:alert(1)", URL_MESSAGE],
    ["https://shop .example.com", URL_MESSAGE],
    ["shop.example.com", URL_MESSAGE],
    ["https://user:secret@shop.example.com", "Remove the login from the URL; save it under Site login instead."],
    [`https://e.com/${"a".repeat(2048)}`, "Use at most 2048 characters."],
  ])("%j -> %s", (value, message) => {
    expect(urlError(value)).toBe(message);
  });

  it("uses the wording of US-4", () => {
    expect(URL_MESSAGE.toLowerCase()).toContain("enter an http(s) url");
  });
});

describe("projectErrors", () => {
  it("names every problem", () => {
    expect(projectErrors({ name: " ", base_url: "ftp://x", description: "d".repeat(1001) })).toEqual({
      name: "Enter a name.",
      base_url: URL_MESSAGE,
      description: "Use at most 1000 characters.",
    });
    expect(projectErrors({ name: "n".repeat(101), base_url: "https://a.b", description: "" })).toEqual({
      name: "Use at most 100 characters.",
    });
    expect(projectErrors({ name: "Shop", base_url: "https://a.b", description: "" })).toEqual({});
  });
});

describe("loginErrors", () => {
  it("needs both, each at most 200 characters", () => {
    expect(loginErrors({ username: " ", password: "" })).toEqual({
      username: "Enter the username or email for the site.",
      password: "Enter the password for the site.",
    });
    expect(loginErrors({ username: "u".repeat(201), password: "p".repeat(201) })).toEqual({
      username: "Use at most 200 characters.",
      password: "Use at most 200 characters.",
    });
    expect(loginErrors({ username: "qa@shop.example", password: "x" })).toEqual({});
  });
});

describe("projectErrorMessage", () => {
  it.each([
    [new ApiError(404, "Not Found"), "This project no longer exists."],
    [new ApiError(409, "Conflict", { detail: "Confirm permission first." }), "Confirm permission first."],
    [new ApiError(409, "Conflict"), "This cannot be done right now."],
    [new ApiError(422, "Invalid"), "Please check the highlighted fields."],
    [new ApiError(0, "Network error", { detail: "Offline." }), "Offline."],
    [new ApiError(0, "Network error"), "The Bug Hunter API cannot be reached."],
    [new ApiError(503, "Unavailable"), "The service is temporarily unavailable. Try again in a few seconds."],
    [new ApiError(500, "Internal"), "Something went wrong. Please try again."],
  ])("%o", (error, message) => {
    expect(projectErrorMessage(error)).toBe(message);
  });
});
