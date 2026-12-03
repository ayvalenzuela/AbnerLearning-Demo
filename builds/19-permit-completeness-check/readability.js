// Flesch reading ease, the same logic as readability.py. Pasted into the n8n "Score readability"
// Code nodes; pipeline.py checks it returns the same score as Python for every letter.
function syllables(word) {
  let w = word.toLowerCase();
  if (w.length <= 3) return 1;
  w = w.replace(/'s$/, '');
  w = w.replace(/(?:[^laeiouy]es|ed|[^laeiouy]e)$/, '');
  w = w.replace(/^y/, '');
  const groups = w.match(/[aeiouy]{1,2}/g) || [];
  return Math.max(1, groups.length);
}

function flesch(text) {
  const WORD = /[A-Za-z]+(?:'[A-Za-z]+)?/g;
  const sentences = text.split(/[.!?]+(?=\s|$)/).filter(s => /[A-Za-z]/.test(s));
  const words = text.match(WORD) || [];
  const syl = words.reduce((a, w) => a + syllables(w), 0);
  const ns = Math.max(1, sentences.length), nw = Math.max(1, words.length);
  return Math.round((206.835 - 1.015 * nw / ns - 84.6 * syl / nw) * 10) / 10;
}
