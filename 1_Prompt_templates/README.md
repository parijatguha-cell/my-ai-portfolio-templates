# Prompt Templates: Before and After

Five tasks, each run with a basic prompt and an improved prompt. Scores are out of 10 for accuracy, following instructions and usefulness. Cost figures in task 2 are made-up sample data.

| # | Task | Before | After |
|---|------|--------|-------|
| 1 | Maintenance note | 5 | 9 |
| 2 | Cost summary | 7 | 8 |
| 3 | Weekly schedule | 4 | 10 |
| 4 | Email | 4 | 9 |
| 5 | Explaining a concept | 4 | 9 |

## 1. Maintenance note

**Before prompt**
```text
Write about this bus: BUS-005, 18397 km and 230 days since service.
```
**Output**
> BUS-005 – Maintenance Overview
> Bus BUS-005 has travelled 18,397 km since its last recorded service and has been 230 days without maintenance. This indicates that the vehicle may be overdue for routine servicing. A maintenance inspection is recommended to assess engine performance, brake condition, tyre health, battery status, and other essential components.
> Recommendation: Prioritize BUS-005 for preventive maintenance to avoid unexpected breakdowns, ensure passenger safety, and maintain reliable vehicle performance.

**After prompt**
```text
You are a fleet assistant. In under 40 words, explain why BUS-005 is overdue: 18,397 km and 230 days since service; limits are 10,000 km and 180 days. Do not diagnose faults or invent facts.
```
**Output**
> BUS-005 is overdue because it has exceeded both service limits: 8,397 km beyond the 10,000 km limit and 50 days beyond the 180-day limit.

**What improved:** Giving the limits and a word count produced a definite, short and checkable answer.

## 2. Cost summary

**Before prompt**
```text
Summarise these costs: Bus 50000, Van 30000, Car 20000.
```
**Output**
> | Vehicle | Cost |
> |---|---|
> | Bus | ₹50,000 |
> | Van | ₹30,000 |
> | Car | ₹20,000 |
> | **Total** | **₹1,00,000** |
>
> Key insights: Highest cost: Bus (₹50,000), 50%. Van: ₹30,000, 30%. Lowest cost: Car (₹20,000), 20%. Total maintenance cost: ₹1,00,000.

**After prompt**
```text
You are a fleet cost analyst. Service costs in INR: Bus 50000, Van 30000, Car 20000. Give 3 bullet points for a manager, using only these numbers. Do not guess causes.
```
**Output**
> - Bus: Highest service cost at ₹50,000.
> - Van: Service cost is ₹30,000.
> - Car: Lowest service cost at ₹20,000.

**What improved:** The format and limits were followed exactly. The answer is basic, so a next version could ask for one suggested action.

## 3. Weekly schedule

**Before prompt**
```text
Schedule these vehicles: BUS-003, BUS-004, CAR-005.
```
**Output**
> Perfect! We'll use the next available service slots for today, 26 December 2026.
> Maintenance schedule requested: 1. BUS-003 2. BUS-004 3. CAR-005
> Awaiting confirmation. I don't have access to your fleet scheduling system, so these bookings have not yet been created.

**After prompt**
```text
Schedule BUS-003 (45 days over limit), BUS-004 (8 days over) and CAR-005 (61 days over) from Monday to Wednesday, one per day, most days over first. Return a table: day, vehicle, reason. Do not add vehicles.
```
**Output**
> | Day | Vehicle | Reason |
> |---|---|---|
> | Monday, 28 Dec | CAR-005 | 61 days over limit – highest priority |
> | Tuesday, 29 Dec | BUS-003 | 45 days over limit |
> | Wednesday, 30 Dec | BUS-004 | 8 days over limit |
>
> Scheduling priority: Most overdue vehicle first. All three vehicles are scheduled, one per day.

**What improved:** Stating the priority rule and output format gave a usable schedule.

## 4. Email

**Before prompt**
```text
Write an email about vehicle service.
```
**Output**
> Dear Team,
> This is to inform you that the vehicles require scheduled maintenance and servicing to ensure they remain in good working condition.
> Kindly review the vehicle service schedule and arrange the necessary maintenance at the earliest. Please ensure that all servicing activities are completed as planned and that the service records are updated accordingly.
> Your cooperation in completing the maintenance on time is appreciated.
> Best regards,
> Fleet Management Team

**After prompt**
```text
Write a polite email under 100 words from a fleet coordinator to a driver, asking them to bring BUS-005 to the workshop on Monday, 28 December 2026 at 9 am and to confirm by reply.
```
**Output**
> Dear Driver,
> I hope you are doing well.
> Kindly bring BUS-005 to the workshop on Monday, 28 December 2026, at 9:00 AM for scheduled maintenance.
> Please ensure the vehicle arrives on time. I would appreciate it if you could confirm your availability by replying to this email.
> Thank you for your cooperation.
> Best regards,
> Fleet Coordinator

**What improved:** Naming the sender, reader, vehicle, time and action made the email ready to send.

## 5. Explaining a concept

**Before prompt**
```text
Explain APIs.
```
**Output (shortened here)**
> The answer was long. It gave a definition and a restaurant example, then added a weather app walkthrough, a table of real apps, API keys, a Python code sample, a glossary and a quiz.

**After prompt**
```text
Explain what an API is to a first-year student in under 80 words, using one everyday example.
```
**Output**
> An API (Application Programming Interface) is a tool that allows two different software applications to communicate and share information.
> Everyday example: Imagine ordering food at a restaurant. You tell the waiter your order, the waiter takes it to the kitchen, and brings your food back.
> Similarly, an API takes a request from one application, communicates with another application, and returns the response.
> In simple words: An API acts as a bridge between two applications.

**What improved:** Setting the reader, length and number of examples removed the extra material.

## What I learned about prompts
Give the facts, the reader, the output format, a length limit and what the AI must not do.
