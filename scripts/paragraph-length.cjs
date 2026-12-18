module.exports = {
  names: ["paragraph-length"],
  description: "Shorten the paragraph to 80 characters instead of wrapping it",
  tags: ["prose"],
  parser: "markdownit",
  function({ parsers }, report) {
    // MD013 checks physical lines. A soft break counts as one space here.
    for (const token of parsers.markdownit.tokens) {
      if (token.type !== "inline" || token.content.length <= 80) continue;
      if (!token.content.includes("\n")) continue;
      report({
        lineNumber: token.lineNumber,
        detail: `Length: ${token.content.length}`,
      });
    }
  },
};
