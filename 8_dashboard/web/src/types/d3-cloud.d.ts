// d3-cloud 1.2.9 ships no types, and @types/d3-cloud pulls in all of @types/d3@3: only what the word cloud uses.
declare module "d3-cloud" {
  export interface CloudWord {
    text?: string;
    font?: string;
    weight?: string | number;
    rotate?: number;
    size?: number;
    padding?: number;
    /** set by the layout: position relative to the centre of the area */
    x?: number;
    y?: number;
  }

  type Accessor<T, R> = (d: T, i: number) => R;

  export interface Cloud<T extends CloudWord> {
    size(size: [number, number]): this;
    words(words: T[]): this;
    padding(padding: number | Accessor<T, number>): this;
    rotate(rotate: number | Accessor<T, number>): this;
    text(text: Accessor<T, string>): this;
    font(font: string | Accessor<T, string>): this;
    fontWeight(weight: string | number | Accessor<T, string | number>): this;
    fontSize(size: number | Accessor<T, number>): this;
    spiral(spiral: "archimedean" | "rectangular"): this;
    random(random: () => number): this;
    on(type: "end", listener: (placed: T[], bounds: unknown) => void): this;
    on(type: "word", listener: (word: T) => void): this;
    start(): this;
    stop(): this;
  }

  export default function cloud<T extends CloudWord = CloudWord>(): Cloud<T>;
}
