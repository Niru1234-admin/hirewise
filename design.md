# HireWise candidate dashboard design

**Scope** · Signed-in candidate dashboard · Design specification v1 · 10 December 2026  
**Intent** · Help a candidate at Surge Global find an open role, then find the application they submitted and understand its recorded status.

## 1. Evidence and decisions

This is a desk review of public product documentation, hiring research, accessibility guidance and the team's attached Untitled UI reference. These are design inputs. Candidate interviews and testing with Surge Global users are still pending. The proposed counts, layout dimensions and pilot targets below are HireWise decisions.

| Evidence reviewed | Decision for HireWise |
| --- | --- |
| [Surge Global Careers](https://surge.global/careers/) and the [Surge Global job board](https://boards.rooster.jobs/3) put the company, open vacancies and hiring process in context. The public careers site describes screening, an assignment, an interview and an offer. | Keep employer context in the identity and job details. Display the application status HireWise actually knows. The public hiring process doesn't establish state transitions, timelines or candidate promises for this prototype. |
| [Indeed My Jobs](https://www.indeed.com/help/job-seekers/articles/205332490-what-is-my-jobs?co=GB&hl=en) separates jobs a candidate is considering from jobs they've acted on. Its extra views serve features such as saved jobs and interviews. | Give browsing and tracking their own destinations. Saved, Interviews and Archived become candidates for navigation only when HireWise supports those workflows. |
| [USAJOBS application status guidance](https://help.usajobs.gov/how-to/application/status) distinguishes application status from job status. | A vacancy closing doesn't change or hide a submitted application. Use the application record's own status. |
| [iCIMS 2024 Talent Experience research](https://www.icims.com/company/newsroom/2024talentexperiencereport/) reports that 44% of surveyed job seekers expected communication at tangible next steps. The [Greenhouse 2024 State of Job Hunting report](https://grnhse-marketing-site-assets.s3.amazonaws.com/production/Greenhouse_State_Of_Job_Hunting_Report_Infographic_2024.pdf#page=6) reports substantial post-interview ghosting in the markets studied. These are vendor-published signals from outside the HireWise pilot. | Show a clear application status and preserve the existing submission confirmation. Avoid invented progress, reply dates and claims of live updates. Measure understanding with actual test users. |
| [Nielsen Norman Group's heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/) emphasise visible system status, familiar language and minimal competing content. | Use direct labels, a visible selected destination, and distinct loading, empty and failure states. Put the page heading immediately above its working content. |
| The supplied Untitled UI dashboard screenshot shows a quiet vertical rail, a selected navigation item and generous, aligned content space. The [sidebar documentation](https://www.untitledui.com/react/components/sidebar-navigations) and [table documentation](https://untitledui.com/react/components/tables) describe reusable building blocks. | Reuse those layout principles and free primitives. HireWise gets an original application-oriented layout with two sidebar links and a single content surface. |
| [GOV.UK Task list](https://design-system.service.gov.uk/components/task-list/) demonstrates readable status text alongside a named item. [WCAG 2.2](https://www.w3.org/TR/WCAG22/) provides reflow, contrast, focus, and status communication criteria. | Keep visible status labels at all widths. Pair colour with text, keep keyboard focus visible and announce meaningful asynchronous changes. |
| [Awesome DESIGN.md](https://github.com/voltagent/awesome-design-md) uses a Markdown design specification to record the rules that keep generated UI consistent. | Keep visual tokens, the content inventory, interaction rules, and acceptance criteria in this file. Use it as the HireWise brief for Codex. |

## 2. Navigation and surface inventory

| Item | Count in v1 | Rule |
| --- | ---: | --- |
| Sidebar destinations | **2** | **Open roles** first and **My applications** second. Open roles is the default signed-in view. |
| Extra tabs inside a view | **0** | The sidebar is the main navigation. Mobile presents the same two destinations inline. |
| Account actions | **1** | **Sign out**, separated from navigation. Use the existing handler. |
| Account identity | **1** | Existing display name if reliable, otherwise email if already available. Display only. Allow a long address to wrap without clipping the navigation. |
| Main page headings | **1 per view** | **Open roles** or **My applications**. Avoid a generic Dashboard heading above a second equivalent title. |
| Main content surfaces | **1 per view** | A divided vacancy list or an application table. Loading, empty and error states replace the content in that same area. |
| Summary cards, chart cards, welcome banners | **0** | The content itself supplies the hierarchy and gives the candidate a next action. |
| Vacancy actions | **1 link per row** | Make the role title the link to existing vacancy detail. An optional trailing chevron can share that same link and is decorative. |
| Application actions | **0 by default** | Add one **View application** link per row only if candidate-owned application detail already exists. Keep static rows noninteractive otherwise. |
| Global search, filters, saved jobs, alerts, sidebar footer links | **0** | Reconsider with an implemented workflow or a demonstrated findability problem. |
| Empty/error state actions | **0–1 per state** | **Browse open roles** for empty My applications and **Try again** for retryable failures. |

**Route and state choice** · Use the existing signed-in entry and vacancy deep links. Follow the project's existing navigation conventions. Represent page destinations as links with an active state and `aria-current="page"` when they have stable URLs. If the current dashboard switches views in place, use the accessible Untitled UI/React Aria tabs pattern with both views reachable by keyboard. Keep selection available when navigating back from a vacancy, using the existing router or history pattern as appropriate. Do not add a routing dependency for this redesign. A hard-refresh test must preserve the behavior supported by the chosen route pattern.

## 3. Views and candidate journeys

### Open roles

1. Show the heading, then one list of open vacancies using the existing eligible listing logic.
2. Each row shows the role title first. Below it, display location, employment type or team only when those fields exist in the current response. Show a deadline if available and already relevant to the listing. Omit missing optional fields and their separators.
3. Selecting a title opens the existing vacancy detail. The vacancy description, AI-use notice, CV attachment and application form stay in that flow. If changing signed-in presentation also touches detail, preserve deep linking, apply behavior and the application's existing return navigation.
4. Keep the current meaningful vacancy order. If none is defined and every vacancy has a valid public deadline, use nearest deadline first with a stable tie-break. Avoid a filter bar in v1.

### My applications

1. Show a single surface with up to three desktop columns: **Role**, **Submitted**, **Status**. Include Submitted only if the app already exposes a reliable submission date. Use an unambiguous format such as `10 Dec 2026` and the app's established timezone convention. Keep column labels available to assistive technology.
2. Use one text label per status. Preserve existing candidate-approved labels. If codes need mapping, confirm the actual API values with Mahasen and the public wording with Sanuli. **Submitted** is appropriate for a confirmed submission. **In review**, **Interview**, **Offer** or **Not selected** are examples to use only if the team already exposes and approves those states. Use **Status unavailable** for absent or unrecognised values. No progress percentage or multi-step timeline.
3. Sort newest first when reliable submission dates are available. Otherwise preserve server order. On phones, keep the same title, date and badge in stacked list rows without lateral page scrolling.
4. Preserve the existing submission confirmation. After a successful application, returning to My applications should show the saved record via the existing refresh/fetch behavior. A closed vacancy may disappear from Open roles while its application stays visible here.

| State | Open roles | My applications |
| --- | --- | --- |
| Loading | “Loading open roles…” with a compact loading treatment | “Loading applications…” with a compact loading treatment |
| Successful empty response | “No open roles right now.” | “You haven’t applied for any roles yet.” and **Browse open roles** |
| Retryable fetch failure | “Couldn’t load open roles.” and **Try again** | “Couldn’t load your applications.” and **Try again** |
| Expired session | Use the existing session handling and candidate sign-in recovery | Same behavior |
| Long content | Title and metadata wrap. No ellipsis-only access to a role title. | Title and status wrap at narrow widths. Keep the status label visible. |

Use a quiet in-flow state message. Announce loading completion or errors when helpful for screen readers. Avoid live-region announcements on every row or every render.

## 4. Visual system

### Colour and brand

The team’s approved sign-in palette supplies the starting values. These are **Surge-inspired HireWise prototype tokens**, pending any official brand kit from Surge. Keep the approved HireWise identity and existing employer attribution. Use an official Surge brand asset only when supplied and approved for this use.

| Role | Colour | Where it goes |
| --- | --- | --- |
| ~60% primary surface | **#FFFFFF** | Work area, role rows, application table |
| ~30% supporting neutral | **#F7F6F5** | Sidebar, subtle surface grouping, neutral hover areas |
| Up to ~10% accent family | **#B91F34** and **#FCECEF** | HireWise mark, primary actions where needed, active nav text/focus and soft active-row fill |
| Ink | **#17171B** | Headings and readable primary text |
| Muted | **#55545D** | Dates and secondary information |
| Divider | **#E5E1E4** | Horizontal row rules and rail separation |
| Semantic states | Existing approved neutral, success or error tokens | Always use a text label. Use neutral for Submitted, and reserve success and error colours for their meanings. |

Treat 60–30–10 as visual emphasis. A sparse screen can legitimately use much less saturated red. Give the active navigation item a lightly tinted fill and medium-weight label. Use red for focus and meaningful actions. Keep a “Not selected” status distinct from a failed request. The proposed solid pairs calculate to 6.35:1 for brand red against white, 5.56:1 for red against the active tint, and 6.92:1 for muted text against the neutral surface. Verify rendered focus, hover and status styles separately.

### Type, spacing and alignment

- Reuse the sign-in font stack. Use **28–32 px / 1.2** for the desktop H1, **24–28 px / 1.25** on mobile, **15–16 px / 1.5** for primary content and **14 px / 1.4** for metadata. Use 600–650 weight for headings and row titles, 400–500 for secondary details.
- Use a **4, 8, 12, 16, 24, 32, 48 px** spacing scale. Use one 1 px divider and a modest **8–12 px** radius where a surface or interactive control needs one. Keep elevation flat across the rail and main surfaces.
- Desktop, from **1024 px**: start with a **224–240 px** rail, a single main column, **32–48 px** main inset, and an approximately **1040 px** content cap aligned to the left. Stack navigation near the top and put account/sign-out in a quiet lower rail section. Keep the rail scrollable if available height is constrained.
- Below **1024 px**: place identity and sign-out in a compact header, then show both navigation items above the content. Use **16–24 px** horizontal padding; use 16 px at 375 px. Keep the visible navigation count at two regardless of width. No drawer is needed for two links.
- Place the first meaningful row close to the heading, with roughly **24 px** separation. Give rows **16 px** vertical padding and let content set their height. Aim for **44 × 44 px** hit areas for primary navigation and controls. Include a visible skip link and one main landmark.
- On narrow breakpoints, use a labelled list for application rows if the table fails to fit. Render desktop and mobile from the same data and shared row formatting. Expose one representation per breakpoint to assistive technology.
- Test at **320, 375, 768, 1024 and 1440 px**, with keyboard, zoom and relevant screen-reader checks. Aim for WCAG 2.2 AA, including 4.5:1 contrast for normal text, visible non-obscured focus, and reflow without page-level horizontal scrolling. Avoid adding motion as dashboard decoration.

## 5. Untitled UI implementation map

| UI | Component decision |
| --- | --- |
| Sidebar and mobile destinations | Inspect the installed Untitled UI base and navigation components. Use free `SidebarNavigationSimple` or its navigation items when compatible with the current routing and the minimal inventory. A small semantic shell using the existing library primitives is acceptable. |
| Open roles | Semantic list and one route link per row. Use the existing link-compatible component if it supports the destination. Avoid simulated link behavior on a clickable div. |
| My applications | Use the free Untitled UI table primitives if compatible with the local version. Render one plain table surface. Skip bulk selection, row menus, and repeated table headers. Preserve keyboard semantics and the equivalent mobile row content. |
| Status | Use a free [Untitled UI Badge](https://www.untitledui.com/react/components/badges) or an existing badge derived from it. Always include the state text. |
| Actions and state feedback | Reuse the installed Untitled UI Button and the existing loading/error semantics. Add an empty-state primitive only if it is free and keeps the state concise. |
| Icons | Use the existing Untitled UI icon family. At most one relevant icon per nav destination. Decorative icons are hidden from assistive technology. |

Review the [Untitled UI React repository](https://github.com/untitleduico/react) and local copied source before adding components. Add only the free source and dependencies actually needed for this dashboard. Build from the app's current configuration and keep CSS/theme changes dashboard-scoped. The full example page and paid templates are outside this implementation.

## 6. Build sequence and visual review

1. **Audit actual code and data.** Find the signed-in return from CandidateAccess, vacancy and application components, current navigation, real API fields, approved status labels and shared Untitled UI source. Record any gaps such as a missing My applications view or absent date. Turn missing product capabilities into explicitly scoped follow-up work.
2. **Build the shell around real views.** Add the rail, compact mobile navigation and page heading. Connect the existing vacancy and application views, route transitions and sign-out. Keep the public Jobs entry and sign-in, registration, staff routes, API, and database outside this change.
3. **Polish rows and states.** Apply the tokens, introduce the two content surfaces, and test long titles and one real application. Verify that a failed request displays its own error state rather than rendering an empty list.
4. **Review screenshots side by side.** Capture Open roles and My applications at desktop and mobile. Use fictional test data for anything shown to lecturers or clients. Remove any element whose purpose you can't explain in a sentence. Check alignment and density at the smallest width first.
5. **Test the two candidate jobs.** With a small formative group of 3–5 available test users, ask them without pointing out navigation: “Find an open role and open its details” and “Find the role you applied to and tell me its status.” Include a phone and a keyboard-only pass. Record first click, completion without help, wrong turns and how participants interpret the status. Pilot target: at least 4 of 5 complete each task unaided if five take part. Repeat after fixing recurring issues. This is a project acceptance target, not an external benchmark.
6. **Ship behind review.** Nirushan owns layout and presentation; Mahasen verifies data fidelity, return navigation, loading/error/empty states, sign-out and mobile/keyboard behavior. Link the dashboard Jira task to the existing vacancy and application-tracking stories. Attach the review screenshots and results before merge.

### Reject in design review

- A third destination with no real workflow, a card containing only a count, duplicate navigation or a duplicated button for a row.
- Decorative hero art, gradients, glass effects, coloured tile grids, blanket pills, heavy shadows or prominent anonymous avatars.
- A welcome headline that pushes vacancies below the fold, a status badge with no text, a red panel competing with role titles or pending statuses styled as errors.
- Fake metrics, made-up job descriptions or application statuses, placeholder contact links, an AI score seen by candidates, or a promised reply date.
- Any redesign that breaks the existing vacancy link, application confirmation, signed-in session, or sign-out route.

### Handoff to Codex

> Implement only the signed-in candidate dashboard described in this file. Inspect the current data, navigation, components and working tree first. Reuse the app's existing Untitled UI base components and keep styles scoped to the dashboard. Keep the two-destination inventory and use real existing data. Preserve the tested authentication, vacancy detail, CV, application submission and sign-out behavior. Keep API and database changes outside this design task. Run the frontend lint and production build, verify responsive and keyboard behavior if possible, and report the files changed, screenshots checked, and checks still pending. Preserve local work and leave staging and pushing for the owner.

**Out of scope for this spec** · Candidate and staff login redesign, recruiter dashboard, animation, brand asset production and new hiring workflows.
