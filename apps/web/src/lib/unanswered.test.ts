import {expect, it, vi} from "vitest";
import {askedByHead, unanswered} from "./unanswered";

it("knows what can be answered when it is asked again", () => {
  expect([0, 429, 500, 503].map(status => unanswered({status}))).toEqual([true, true, true, true]);
  expect([400, 401, 404, 409].map(status => unanswered({status}))).toEqual([false, false, false, false]);
  expect([unanswered(new TypeError()), unanswered(new Error()), unanswered(null)]).toEqual([true, false, false]);
});
it("asks once more where the failure was there at once, for it can be older than the scripts", async () => {
  const ask = vi.fn().mockRejectedValueOnce({status: 503}).mockResolvedValue("list");
  await expect(askedByHead(ask)).resolves.toBe("list");expect(ask).toHaveBeenCalledTimes(2);
  const never = vi.fn().mockRejectedValue({status: 503});
  await expect(askedByHead(never)).rejects.toEqual({status: 503});expect(never).toHaveBeenCalledTimes(2);
});
it("does not ask again what was refused, nor what was waited for", async () => {
  const refused = vi.fn().mockRejectedValue({status: 401});
  await expect(askedByHead(refused)).rejects.toEqual({status: 401});expect(refused).toHaveBeenCalledTimes(1);
  vi.useFakeTimers();
  const slow = vi.fn(() => new Promise((_, fail) => setTimeout(() => fail({status: 0}), 15_000))), waited = askedByHead(slow).catch((error: unknown) => error);
  await vi.advanceTimersByTimeAsync(15_000);
  expect(await waited).toEqual({status: 0});expect(slow).toHaveBeenCalledTimes(1);vi.useRealTimers();
});
