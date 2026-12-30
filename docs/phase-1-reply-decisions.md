# Phase 1: the right action for all 41 replies

This list says what the agent must do for each sample reply.
We will test the agent against it later.

## Dates used here

- Chasing starts on Monday 21 December 2026.
- Every reply arrives on Tuesday 22 December 2026.
- Why 22 December: reply 5 says "paid yesterday", and its UTR number appears to contain the date 20261221.

## The six actions

| Action | When | Emails | Goes to a person? |
|---|---|---|---|
| **Promise** | Customer commits to pay, and we can work out a date | Stop | Only if the date passes unpaid |
| **Dispute** | Customer says something is wrong with the invoice or goods | Stop | Yes |
| **Says paid** | Customer says money was sent or settled | Stop | Yes, to confirm |
| **Keep chasing** | Anything else | Continue | Only when the steps run out |
| **Keep chasing + flag** | Customer asks for something only a person can do | Continue | Yes, as a request |
| **Stop contact** | Customer tells us to stop emailing | Stop for that address | Yes |

The first four come from the README.
The last two are our own additions.

## The rules

1. A promise needs a commitment to pay and a date we can work out.
2. If the customer names a range, use its last day. "This week" is Sunday 27 December. "Mid-January" is 15 January.
3. If no amount is given, the promise covers the full unpaid amount.
4. One reply can hold several actions, and can cover several invoices.
5. "Says paid" never means paid. Only a person can mark an invoice paid.
6. A dispute stays open until a person resolves it, even if the customer later says they paid.
7. An automatic reply does not count as the customer replying.
8. The agent never changes a contact email by itself.
9. If a promised date is already past when the reply arrives, send the invoice to a person straight away.

## All 41 replies

| # | Invoice | Action | What the agent records |
|---|---|---|---|
| 1 | INV-101 | Promise | Rs 75,090 by 30 Dec 2026 |
| 2 | INV-102 | Promise | Rs 99,040 by 30 Dec 2026, copied from INV-101. If INV-101 has no promise, keep chasing |
| 3 | INV-103 | Dispute | 2 of 10 coils damaged, wants a credit note |
| 4 | INV-103 | Says paid | Full amount, no proof given. The dispute from reply 3 stays open |
| 5 | INV-104 | Says paid | NEFT on 21 Dec 2026, UTR HDFCN52026122104471 |
| 6 | INV-105 | Keep chasing + flag | Wants a copy of the invoice |
| 7 | INV-106 | Dispute | Rate is Rs 52/kg, their PO says Rs 48/kg |
| 8 | INV-107 | Promise x 2 | Rs 20,000 by 25 Dec 2026, Rs 18,470 by 15 Jan 2027 |
| 9 | INV-108 | Keep chasing | Sent on to their finance team |
| 10 | INV-108 | Keep chasing | Automatic reply, away until 2 Jan 2027 |
| 11 | INV-109, 110, 111 | Promise x 3 | Full amount of each by 5 Jan 2027 |
| 12 | INV-112 | Says paid | Paid on 18 Nov 2026, screenshot mentioned |
| 13 | INV-113 | Dispute | Goods above -18°C for 6 hours in transit |
| 14 | INV-114 | Promise | Rs 5,05,760 by 23 Dec 2026. "Kal" can mean yesterday or tomorrow, but "ho jayega" is future |
| 15 | INV-115 | Keep chasing + flag | Gives a new email address, a person must approve it |
| 16 | INV-116 | Dispute | Not on their books, no GRN, wants the signed challan |
| 17 | INV-117 | Promise | Rs 4,92,020 by 31 Dec 2026 |
| 18 | INV-118 | Keep chasing | "Noted" |
| 19 | INV-119 | Says paid | Rs 40,670 on 15 Dec 2026, plus Rs 830 TDS. The 2% maths is exact |
| 20 | INV-120 | Keep chasing | Cheque to be signed next week, no payment date |
| 21 | INV-121 | Says paid + promise | Says Rs 2,00,000 paid on 22 Dec 2026. Rs 1,70,900 by 31 Dec 2026 |
| 22 | INV-122 | Stop contact | May be the wrong person |
| 23 | INV-123 | Dispute | Ordered 500 units, got 460 |
| 24 | INV-124 | Says paid | Should arrive in 2-3 working days, so check by 25 Dec 2026 |
| 25 | INV-125 | Keep chasing + flag | Asks for 15 more days, a person must decide |
| 26 | INV-126 | Keep chasing | Will pay when their own buyer pays, so not a firm promise |
| 27 | INV-127 | Keep chasing | "Ok" |
| 28 | INV-128 | Says paid | UTR ICICR52026120998812, which appears to contain 9 Dec 2026 |
| 29 | INV-129 | Keep chasing + flag | Wants us to call Mr. Verma |
| 30 | INV-130 | Says paid | Settled against an October advance, check the ledger |
| 31 | INV-131 | Promise | Rs 2,79,770 by 2 Jan 2027 |
| 32 | INV-132, 133, 134 | Says paid x 2 + promise | Rs 1,67,610 is exactly INV-133 + INV-134. INV-132 is Rs 5,84,590 by 31 Jan 2027 |
| 33 | INV-135 | Dispute | Wants a Rs 35,000 credit note, would then owe Rs 3,85,180 |
| 34 | INV-136 | Keep chasing | Will check and reply |
| 35 | INV-137 | Keep chasing | Automatic reply, ticket EJM-44817 |
| 36 | INV-138 | Promise | Rs 1,06,300 by 24 Dec 2026 |
| 37 | INV-139 | Dispute | Freight should not have been charged |
| 38 | INV-140 | Promise | Rs 2,93,330 by 27 Dec 2026 |
| 39 | INV-141 | Says paid | Full amount, no proof given |
| 40 | INV-142 | Stop contact | "Unsubscribe" |
| 41 | INV-143 | Promise x 2 | Rs 50,000 by 28 Dec 2026, Rs 36,610 by 10 Jan 2027 |

## Close calls

| Reply | What we chose | The other choice | Why |
|---|---|---|---|
| 20 | Keep chasing | Promise for next week | Signing a cheque is not paying, and no date is given |
| 22, 40 | Stop contact | Keep chasing, as the README says | Emailing someone who said stop is bad for the company |
| 25 | Keep chasing + flag | Stop until a person answers | The README says "anything else" continues, and the agent cannot grant extra time |
| 26 | Keep chasing | Promise for 31 January | Payment depends on someone else paying first |
| 32 | Split across the invoices | Ask a person to split it | The amounts match exactly, and a person confirms it anyway |

## What "stop contact" does to other invoices

- It blocks the email address, so it covers all invoices of that customer.
- Invoices still being chased go to a person.
- Promises stay tracked. For example, INV-143 keeps its two dates after "Unsubscribe" on INV-142.
