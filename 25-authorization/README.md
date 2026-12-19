# 25 · Authorization

> Check "may this user do this to this object?" on every request, not just "is this user logged in?".

![The same request with a login check only, which leaks the document, and with a policy check on every request, which answers 404](../assets/25-authorization.svg)

## The problem

Your app stores documents for many companies at `/docs/{id}`. Every endpoint checks that the request comes from a logged-in user. Then an ordinary employee at one company notices their own document is `/docs/1jk`, changes it to `/docs/1jl`, and is reading a stranger's file. In this chapter's demo, that one login reads **2,987 documents belonging to other people, in all 3 companies**.

That bug has a name, and it's common enough that OWASP's 2023 list of API security risks puts it **first**. Logging in proved who the user is. Nothing checked what they're allowed to touch.

## How it works

Two questions, often confused:

- **Authentication** asks "who are you?". A login, a session or a token answers it.
- **Authorization** asks "may *you* do *this* to *this object*?". Only your own rules can answer it.

An API that checks only the first has an **IDOR** (insecure direct object reference): the client sends an object's ID, and the server uses it without checking that the user may touch that object. OWASP's API list calls it **BOLA** (broken object level authorization).

The fix has four parts:

1. **One policy, in one function.** `is_allowed(user, action, document)` holds every rule: owners may do anything, people a document was shared with may read it, and admins may read and delete within their own company.
2. **Deny by default.** Each "yes" is a rule; reaching the end of the function means "no". A missing rule then fails safe: someone gets refused, instead of everyone getting in.
3. **Check on every request, in one place.** Every endpoint loads documents through one checked function. A new endpoint can't forget the check without visibly going around it. That includes list and search endpoints, which must filter by the same policy.
4. **Check the company first.** In a system shared by many customers, each customer is a **tenant**. Tenant isolation is the first rule, so no later rule (not even "admin") can cross it.

**404, not 403.** When a user may not see a document, the API can say **403 Forbidden** or pretend it doesn't exist with **404 Not Found**. A 403 confirms that the ID is real, which tells a scanner exactly which IDs to try later. Answering 404 for both makes a forbidden document indistinguishable from a missing one. Once a user can already read a document, its existence is no longer secret, so refusing an edit, delete or share answers **403 Forbidden** instead.

**What about random IDs?** [Chapter 05](../05-url-shortener/) showed that random codes can't be found by guessing. They help here too, but they *hide* documents, they don't *protect* them. IDs end up in shared links, emails, screenshots and logs, and anyone holding one can still use it. This chapter's API takes its IDs from chapter 05's generators, so the demo can show both.

## The code

All in [authorization.py](authorization.py):

- [`is_allowed`](authorization.py#L48-L61) is the whole policy: tenant check first ([line 54](authorization.py#L54)), then one rule per "yes", then deny by default ([line 61](authorization.py#L61)). An unknown action raises an error instead of quietly becoming a yes or a no.
- [`_load`](authorization.py#L81-L92) is the only way endpoints reach a document. It checks the policy and, by default, raises the same `NotFound` with the same message for "missing" and "not yours". The one exception ([line 88](authorization.py#L88)): a user who may already read the document gets `Forbidden`, because its existence is no secret to them.
- [`share`](authorization.py#L109-L115) checks the *target* too: an owner may not share a company document with someone outside the company.
- [`list_readable`](authorization.py#L117-L122) filters by the same policy, because a list endpoint is an endpoint.
- [`DocumentAPI(check=False)`](authorization.py#L72-L125) is the bug: login only. The demo runs both versions on identical data.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: an in-memory API with 3 companies, 300 users and 3,000 documents. The attacker is a normal user with a valid login; nothing is hacked except the missing check. Real output:

![Animated recording of python demo.py](../assets/demos/25-authorization.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: an in-memory document API, 3 companies, 300 users, 3,000 documents.
            The attacker is an ordinary employee with a valid login.

[1/4] Only the login is checked. IDs are sequential, so the attacker counts upward:
      read 2,987 documents belonging to other people, in 3 of 3 companies

[2/4] Only the login is checked. IDs are random, 7 characters:
      10,000 guessed IDs: read 0 documents
      25 IDs seen in shared links, emails and logs: read 25 of 25

[3/4] Every request is checked against the policy, deny by default.
      The attacker tries all 3,000 real IDs: read 0 documents that aren't theirs.
      Refused 2,987; still readable: their 10 own and 3 shared with them

[4/4] What does a refusal SAY? 4,000 probes: 2,000 real IDs, 2,000 made up
      'not yours' answered as        403s      404s   real IDs it revealed
      403 Forbidden                 1,987     2,000                  1,987
      404 Not Found                     0     3,987                      0

RESULT: checking only the login let one employee read 2,987 other people's documents.
        Random IDs hid them until IDs leaked (25 of 25 read).
        Checking every request: 0.
```
<!-- demo-output:end -->

What to notice:

- **Part 1 is the whole bug.** With only the login checked and sequential IDs, counting upward read 2,987 other people's documents in 3 of 3 companies. Nothing was guessed or broken; the attacker just asked.
- **Part 2: random IDs hide documents, they don't protect them.** 10,000 guesses at random IDs found 0 documents, as in chapter 05. But all 25 IDs that leaked through links, emails and logs worked, 25 of 25. If the check is missing, anyone holding an ID can use it.
- **Part 3 is the fix.** With the policy checked on every request, trying all 3,000 real IDs read 0 documents that weren't theirs. The 10 they own and the 3 shared with them still work: authorization should refuse the wrong people, not everyone.
- **Part 4: what the refusal says matters.** Answering 403 told the attacker that 1,987 of their probes were real IDs. Answering 404 made those documents look like the 2,000 made-up IDs, so the probes revealed 0.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`CODE_LENGTH = 3`**: random IDs of 3 characters instead of 7. How many documents do 10,000 guesses read now?
   <details><summary>Answer</summary>

   <!-- predict: CODE_LENGTH = 7 => CODE_LENGTH = 3 -->
   ```text
   10,000 guessed IDs: read 122 documents
   ```
   122. There are only 62^3 = 238,328 possible IDs and 3,000 of them are real, so about 1 guess in 79 hits a document: 10,000 x 3,000 / 238,328 is about 126 expected. At 7 characters, 62^7 is about 3.5 trillion, and the same 10,000 guesses expect about 0.000009 hits. Random IDs make guessing hopeless only when the space is huge, and they never stop a leaked ID: still 25 of 25.
   </details>

2. **`CODE_LENGTH = 4`**: 4 characters. Safe enough?
   <details><summary>Answer</summary>

   <!-- predict: CODE_LENGTH = 7 => CODE_LENGTH = 4 -->
   ```text
   10,000 guessed IDs: read 2 documents
   ```
   2 documents, close to the 2.03 the arithmetic predicts. Small, but an attacker doesn't stop at 10,000 guesses: a script makes millions a day. Every extra character multiplies the space by 62. Even so, the ID length is not the defence; the check in part 3 is, which reads 0 whatever the IDs look like.
   </details>

## Trade-offs

Who decides what? The three common models, which real systems mix:

| Model | Decides by | Good for | Weak at |
|---|---|---|---|
| **RBAC** (role-based access control) | The user's role: admin, editor, viewer | Coarse permissions: "admins may delete" | Per-object rules: "may read *this* document"; roles multiply |
| **ABAC** (attribute-based) | Attributes of the user, object and request: company, owner, time | Rules like "same company and owner" (this chapter) | Explaining why a request was allowed; testing many combinations |
| **ReBAC** (relationship-based) | A graph of relations: owner of, member of, shared with, inside folder | Sharing and nested groups, as in document and photo apps | Needs a store for the relation graph and fast lookups in it |

The OWASP Authorization Cheat Sheet recommends attribute- and relationship-based checks over role-based ones, because they express per-object rules directly.

- **Where the check lives.** In each endpoint, it's easy to forget once. In one loader (as here) or in middleware, a new endpoint gets it for free. Inside the database query, as a filter on company and owner, it also covers lists and search, but the same rules then exist in two languages and must agree.
- **Hiding existence has a cost.** A 404 for "not yours" also confuses legitimate users who should ask for access. Use 403 where a user may know the object exists, such as a link to a colleague's document they can request.
- **What this chapter leaves out:** authentication itself (sessions and tokens), checks on individual fields (OWASP's API3), checks on whole functions such as admin endpoints (OWASP's API5), audit logs, and caching authorization decisions.

## How it's done in production

- **OWASP API Security Top 10 (2023)** ranks broken object level authorization as API1, its top risk. Its prevention advice: check that the logged-in user may perform the action on the record "in every function that uses an input from the client to access a record in the database", prefer random and unpredictable IDs, and write tests for the authorization mechanism.
- **The OWASP Authorization Cheat Sheet** says to deny by default, and to validate permissions on every request: "Remember an attacker only needs to find one way in." On IDs, it says making them hard to guess "is generally not sufficient by itself": access to the object must be checked.
- **GitHub's REST API** returns 404 instead of 403 for a private resource when the request isn't properly authenticated, "to avoid confirming the existence of private repositories". HTTP itself allows this: RFC 9110 says a server that wishes to "hide" the existence of a forbidden resource may answer 404.
- **AWS IAM** denies by default: "By default, all requests are implicitly denied" (the account's root user is the exception), and an explicit deny in a policy overrides any allow.
- **Google's Zanzibar** (USENIX ATC 2019) is one relationship-based authorization system for hundreds of Google services, including Calendar, Cloud, Drive, Maps, Photos and YouTube. Its paper reports trillions of access control lists, millions of authorization requests per second, and 95th-percentile latency under 10 ms.

## Interview angle

1. "What's the difference between authentication and authorization?" Authentication proves who the user is; authorization decides what that user may do to a specific object. An API can get the first right and still leak everything. *Likely follow-up:* which status codes go with each? 401 when the user isn't authenticated; 403 when they are but may not do it, or 404 when even the object's existence should stay hidden.
2. "How would you find IDOR bugs in an existing API?" Use two test users from different companies. For every endpoint that takes an ID, request user A's object as user B and expect a refusal. Automate it, so every new endpoint gets the test. *Likely follow-up:* why not rely on code review? There are many endpoints and one missed check is enough; a test runs on every change, a reviewer gets tired.
3. "Where should the authorization check live?" In one place every data access passes through: a shared loader, middleware, or the query itself. Not copied into each handler, where one will eventually be missed. *Likely follow-up:* what about list and search endpoints? They must filter by the same policy; a search that returns another company's rows is the same bug.
4. "Do UUIDs fix IDOR?" No. They stop guessing (the demo's 10,000 guesses found 0), but IDs leak through shared links, logs and browser history, and the demo read 25 of 25 leaked ones. *Likely follow-up:* so are random IDs pointless? No: they stop counting through every record, so a missed check leaks less. OWASP recommends them as well as the check, not instead of it.
5. "403 or 404 for an object the user can't see?" 404 when the object's existence is itself sensitive, as GitHub does for private repositories; 403 when the user may know it exists and could ask for access. *Likely follow-up:* can a 404 still leak? If refusing a real object does more work than missing one, response times can differ. Make both paths look the same from outside.
6. "RBAC, ABAC or ReBAC?" Roles for coarse permissions (admin), attributes for context (same company, owner), relationships for sharing (shared with, member of a team, inside a folder). Most real systems mix them. *Likely follow-up:* how does Google handle sharing across its products? Zanzibar: one relationship-based service that answers authorization checks for Drive, Photos, YouTube and others.
7. "How do you keep authorization checks fast?" Load the object once and check the policy in memory, as this chapter does; keep the tenant ID on every row so the database can filter; cache decisions only briefly. *Likely follow-up:* what's the risk of caching decisions? Revoked access keeps working until the cache entry expires, so keep it short or clear it when permissions change.
8. "You run a multi-tenant SaaS. How do you make sure tenant A never sees tenant B's data?" Take the tenant from the session, never from the request; check it first in every policy; put the tenant column in every query; and test cross-tenant access on every endpoint. *Likely follow-up:* what if a bug gets past the app? A second wall below it: separate databases or schemas per tenant, or a database rule that filters rows by tenant.

## Red flags

- **"The user is logged in, so it's fine."** Authentication says who; it says nothing about which records they may touch.
- **Trusting the client for authorization data:** a tenant ID, role or `isAdmin` flag taken from the URL or request body instead of the server-side session.
- **"Our IDs are UUIDs, so nobody can get in."** Unguessable isn't the same as protected; IDs leak.
- **Hiding the button and calling it security.** A check that lives only in the user interface stops nobody who sends the request directly.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Spot the scan:** record every refused request, then flag users with many refusals, the shape of an IDOR scan. *Hint:* append to `self.denied` in both refusal branches of `_load`; `collections.Counter` does the counting.
2. **Shares that expire:** a share can end at a set time, and from then on both `read` and `list_readable` refuse it. *Hint:* store an expiry per reader and give `is_allowed` a `now` argument. Both endpoints already go through `is_allowed`, so passing the clock's reading there keeps them in step.

## Go further

- OWASP, [API1:2023 Broken Object Level Authorization](https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/): the risk, attack scenarios and prevention.
- OWASP, [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html): deny by default, validate every request, IDs that can be guessed.
- MITRE, [CWE-639: Authorization Bypass Through User-Controlled Key](https://cwe.mitre.org/data/definitions/639.html).
- GitHub Docs, [Troubleshooting the REST API](https://docs.github.com/en/rest/using-the-rest-api/troubleshooting-the-rest-api): why private resources answer 404.
- [RFC 9110 §15.5.4, 403 Forbidden](https://www.rfc-editor.org/rfc/rfc9110#section-15.5.4): hiding a forbidden resource behind 404.
- AWS, [How AWS enforcement code logic evaluates requests to allow or deny access](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic_policy-eval-denyallow.html): implicit deny and explicit deny.
- Pang et al., [Zanzibar: Google's Consistent, Global Authorization System](https://www.usenix.org/conference/atc19/presentation/pang) (USENIX ATC 2019).
