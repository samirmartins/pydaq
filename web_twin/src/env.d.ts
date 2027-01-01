declare module "*.css" {}
declare module "katex" {
  interface KatexOptions {
    displayMode?: boolean;
    throwOnError?: boolean;
    strict?: string | boolean;
    output?: "html" | "mathml" | "htmlAndMathml";
  }
  const katex: {
    renderToString(expression: string, options?: KatexOptions): string;
  };
  export default katex;
}
