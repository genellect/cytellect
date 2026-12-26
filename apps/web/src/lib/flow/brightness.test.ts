import {describe, expect, it, vi} from "vitest";
import {commonRange, createBrightness, levelsOf, onScale} from "./brightness";

const steps = (counts: Record<number, number>) => Array.from({length: 256}, (_, step) => counts[step] ?? 0);

describe("the scale of brightness of a stain", () => {
  it("knows between which values an image is seen well", () => {
    // Nearly all of it is background, a hundredth nuclei, and a speck that is far brighter than they are.
    expect(levelsOf({black: 100, white: 10300}, steps({0: 10, 2: 9880, 10: 99, 255: 11}))).toEqual({black: 180, white: 500});
    // An image of one value keeps the scale of its picture.
    expect(levelsOf({black: 7, white: 8}, steps({0: 100}))).toEqual({black: 7, white: 8});
  });

  it("goes from the background of most images to the brightest images", () => {
    const image = (black: number, white: number) => ({black, white});
    expect(commonRange([image(100, 400), image(110, 2000), image(0, 300)])).toEqual({black: 100, white: 2000});
    // One of forty does not make the others dark.
    expect(commonRange([...Array.from({length: 39}, (_, index) => image(100, 400 + index)), image(100, 60000)])).toEqual({black: 100, white: 437});
    expect(commonRange([])).toBeNull();
    const flat = commonRange([image(5, 5), image(5, 5)])!;
    expect(flat.white).toBeGreaterThan(flat.black);
  });

  it("shows equal values equally bright, whatever scale their pictures were drawn on", () => {
    const common = {black: 100, white: 1100}, shown = (value: number, own: {black: number; white: number}) => {const {slope, offset} = onScale(own, common);return slope * (value - own.black) / (own.white - own.black) + offset;};
    for (const own of [{black: 0, white: 600}, {black: 90, white: 65535}, {black: 300, white: 700}]) expect(shown(600, own)).toBeCloseTo(.5, 10);
  });

  it("follows the pictures as they come, and tells it only when it can be seen", () => {
    vi.useFakeTimers();
    try {
      const own = createBrightness(100), told = vi.fn(), stop = own.subscribe(told);
      expect(own.range("c1 uint16")).toBeNull();
      own.note("c1 uint16", "a", {black: 100, white: 500});
      expect(own.range("c1 uint16")).toEqual({black: 100, white: 500});
      const first = own.range("c1 uint16");
      own.note("c1 uint16", "b", {black: 100, white: 503});vi.advanceTimersByTime(100);
      expect(own.range("c1 uint16")).toBe(first);
      own.note("c1 uint16", "c", {black: 100, white: 900});own.note("c1 uint16", "d", {black: 100, white: 1000});
      expect(told).toHaveBeenCalledTimes(1);
      vi.advanceTimersByTime(100);
      expect(told).toHaveBeenCalledTimes(2);
      expect(own.range("c1 uint16")).toEqual({black: 100, white: 1000});
      // Another type of numbers has a scale of its own.
      own.note("c1 uint8", "e", {black: 0, white: 255});
      expect([own.range("c1 uint8"), own.range("c1 uint16")]).toEqual([{black: 0, white: 255}, {black: 100, white: 1000}]);
      expect([own.levels("c1 uint16", "c"), own.levels("c1 uint16", "nobody")]).toEqual([{black: 100, white: 900}, null]);
      stop();
      own.note("c1 uint8", "f", {black: 0, white: 100});vi.advanceTimersByTime(100);
      expect(told).toHaveBeenCalledTimes(3);
    } finally {vi.useRealTimers();}
  });

  it("does not count an image that was taken out", () => {
    vi.useFakeTimers();
    try {
      const own = createBrightness(100);
      own.use(new Set(["a", "b", "bright"]));
      for (const [image, white] of [["a", 400], ["b", 500], ["bright", 9000]] as const) own.note("c1 uint16", image, {black: 100, white});
      vi.advanceTimersByTime(100);
      expect(own.range("c1 uint16")).toEqual({black: 100, white: 9000});
      own.use(new Set(["a", "b"]));vi.advanceTimersByTime(100);
      expect(own.range("c1 uint16")).toEqual({black: 100, white: 500});
    } finally {vi.useRealTimers();}
  });
});
