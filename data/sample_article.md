# The real text

This is the source of truth. `tools/build_font.py` substitutes every `real` word
from `data/word_pairs.json` with its `decoy` to produce what goes in the DOM, and
`tools/unmask.py` reverses that from the font alone.

Three words below deliberately CONTAIN a decoy as a substring and must never be
masked -- `start` and `starting` contain `art`, `habit` contains `bit`, and
`courage` contains `age`. They are the on-page proof that the word-boundary
logic works, so do not edit them without re-reading `tests/`.

No masked word is sentence-initial: v1 is lowercase-only, and a capitalized word
stops matching.

---

I keep a short list of things I was bad at. Not to feel humble about it, but to
remember what the start actually feels like.

Every skill I have now began as a week of being slow and wrong. I could not read
a stack trace. I could not hold a chord. The gap between what I wanted to make
and what I could make was wide enough to be embarrassing, and the only thing
that closed it was showing up on the days when nothing worked.

We talk about learning as though it were a purchase. It is closer to a habit:
you practise badly, you notice one small thing, you try again tomorrow. The
people I admire are not the ones who were quick. They are the ones who stayed
curious long after they had earned the right to stop, and who kept the courage
to be a beginner in public.

So try the thing. Build the ugly version. Ask the question that makes you look
green. The cost of a first attempt is an afternoon of discomfort. The cost of
never starting is every door you walk past without noticing that it was there.
