# Start here: your first hour

You don't need to read this repo in order, and you don't need to read much before running something. This page is one hour, four stops. At each stop you'll answer a question **before** you run the demo, then let the demo tell you whether you were right.

Guessing first is the point. A number you predicted and got wrong is one you'll remember in an interview; a number you only read is gone by tomorrow.

All you need is Python 3.11 or newer, and nothing to install:

```bash
git clone https://github.com/mannietech15/system-design-mastery.git
cd system-design-mastery
```

No Python here? Open the repo in [GitHub Codespaces](https://codespaces.new/mannietech15/system-design-mastery) and use its terminal.

## Stop 1: adding a server (10 minutes)

You run a cache on 4 servers, and each key goes to server `hash(key) % 4`. Traffic grows, so you add a 5th server.

**Write down your guess:** what share of the keys now live on a different server, and have to be fetched from the database again? Then guess again for a **hash ring**, the alternative the chapter builds.

```bash
cd 03-consistent-hashing && python demo.py && cd ..
```

Then read [chapter 03](03-consistent-hashing/) down to "Run it". It explains why one formula reshuffles almost everything and the other moves only what it must, and why Python's own `hash()` would make two app servers disagree about where a key lives.

## Stop 2: the retry that charges twice (15 minutes)

A shop calls a payment API. The charge goes through, but the reply is lost on the way back, so the shop times out and retries.

**Write down your guess:** out of many such payments, how many customers get charged twice? And what's the smallest change to the request that makes the answer zero?

```bash
cd 13-idempotency-and-retries && python demo.py && cd ..
```

Then read [chapter 13](13-idempotency-and-retries/). Its third part is a second surprise: 1,000 clients that all retry after the same delay hit the server in the same instant, and a little randomness (jitter) spreads them out.

## Stop 3: how many servers? (15 minutes)

Every interview has a moment where you're asked how big the system is. Here's the rule people quote: keep servers about 70% busy at peak.

**Write down your guess:** a server that's 50% busy makes each request take about 2 times its actual work, because some requests wait in a queue. At 95% busy, is it about 3 times, 6 times or 16 times?

```bash
cd 26-capacity-estimation && python demo.py && cd ..
```

Then read [chapter 26](26-capacity-estimation/). It turns "100 million links a month" into a server count in five steps of arithmetic, and checks each rule of thumb against a simulation instead of taking it on trust.

## Stop 4: a whole design (20 minutes)

The chapters are building blocks. A [design](designs/) wires several together and runs a full interview answer. "Design Twitter's timeline" comes down to one choice: copy each post into every follower's timeline when it's posted (push), or build the timeline when it's read (pull).

**Write down your guess:** which one falls behind when a few users have thousands of followers, and is there a way to get the good half of each?

```bash
cd designs/04-news-feed && python demo.py && cd ../..
```

Then read [Design 04](designs/04-news-feed/). It imports two chapters unchanged (a queue and a cache), and its last line checks that all three strategies show every user the same timeline.

## You've done the hour. What next?

Every chapter works the way these four did. When one interests you, finish it like this:

1. **Predict, then run.** Each chapter's README has experiments: change one constant in `demo.py`, predict, run. The answers are quoted from real runs, and CI re-checks them on every change.
2. **Read the tests.** `python -m unittest` in the chapter folder, then find the test that states the chapter's main property.
3. **Answer the interview questions out loud** before opening the hints.
4. **Build a challenge:** `python challenges.py` fails until you've built the feature it describes.

Then pick the route that fits you:

- **An interview soon:** the short routes in [How to study](README.md#how-to-study), then the [mock interviews](interviews/).
- **A month:** the [4-week study plan](STUDY_PLAN.md), one chapter a day with a mock interview each week.
- **The night before:** the [cheat sheet](CHEATSHEET.md), and `python quiz.py` for 10 random questions.
- **Just curious:** the [chapter list](README.md#the-chapters). Raft ([chapter 18](18-raft-consensus/)) is the deep end: 200 randomized crash-and-partition runs, checked for safety.

Found a number that looks wrong, or a demo that's too simple to be honest? [Open an issue](https://github.com/mannietech15/system-design-mastery/issues). Corrections are fixed and credited.
