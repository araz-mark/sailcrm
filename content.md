# SIAL Accountants – Medical Professionals Discovery Call and Prospect Qualification Forms

## 1. Project objective

Update the existing SIAL Accountants prospect enquiry and discovery call booking system to include intelligent, conditional questionnaires based on the medical profession, business type and circumstances selected by the prospect.

The objectives are to:

- Collect relevant information before prospects book a discovery call.
- Understand their accounting, tax, business and NHS pension requirements.
- Identify prospects looking to appoint or change accountants.
- Understand their motivation for contacting SIAL Accountants.
- Identify prospects primarily looking for pricing or technical advice.
- Encourage prospects to use our Get a Quote facility where appropriate.
- Improve the quality of discovery calls.
- Avoid asking irrelevant or repetitive questions.
- Help our team prepare for meetings in advance.
- Improve prospect qualification and conversion rates.

For this phase, focus exclusively on the medical sector. Do not implement questionnaires for dental, optical, pharmacy or other non-medical sectors.

---

# 2. General form requirements

Please implement the following functionality:

- Use conditional logic to display profession-specific questions based on the prospect's selected medical profession.
- Universal questions should be displayed to all medical prospects.
- Profession-specific questions should only appear for the relevant profession.
- Single-selection questions should use radio buttons or selectable option cards.
- Multiple-selection questions should use checkboxes.
- Free-text questions should use text inputs or text areas as appropriate.
- Where "Other" is selected, display an optional text field asking the prospect to specify.
- Where "Not applicable" or "None" is available in a multiple-selection question, prevent it from being selected alongside conflicting options.
- Clearly distinguish required and optional questions.
- Do not require prospects to disclose their annual personal income or business turnover at this stage.
- Retain answers when a prospect navigates backwards and forwards within the form.
- If the prospect changes their profession, remove answers relating to the previous profession from the submitted data.
- Do not ask the prospect to provide information that has already been captured through another part of the website or Get a Quote process.
- Make the form responsive and suitable for desktop, tablet and mobile devices.
- Use the existing SIAL Accountants branding, design system, components and styling.
- Use a clean, professional, welcoming and user-friendly interface.
- Consider a multi-step form with a progress indicator rather than displaying every question on a single page.
- Store all answers using structured field identifiers so they can be integrated with Calendly, CRM systems, internal notifications and future reporting.
- Make questions, answer options, required status and conditional visibility configurable wherever practical.
- Do not hardcode future pricing page URLs if a configurable route is available.

---

# 3. Universal questions

These questions apply to all medical professionals and medical business prospects.

## U1. Which best describes you?

Selection type: Single selection

Required: Yes

Options:

- GP partner – personal accounting and tax
- GP practice – on behalf of the practice
- Salaried GP
- Locum GP
- NHS hospital consultant
- Private medical consultant / specialist
- Hospital doctor / specialty doctor / SAS doctor
- Trainee doctor / registrar / foundation doctor
- Hospital locum doctor
- Primary Care Network (PCN) / GP federation
- Other medical professional

Conditional routing:

- NHS hospital consultant → Section A
- Salaried GP → Section B
- Locum GP → Section C
- GP partner – personal accounting and tax → Section D
- GP practice – on behalf of the practice → Section E
- Hospital doctor / specialty doctor / SAS doctor → Section F
- Trainee doctor / registrar / foundation doctor → Section G
- Hospital locum doctor → Section H
- Private medical consultant / specialist → Section I
- Primary Care Network (PCN) / GP federation → Section J
- Other medical professional → Universal questions and a general circumstances text field

## U2. What are you looking for help with?

Selection type: Multiple selection

Required: Yes

The available options must depend on the medical profession selected in U1.

Use the relevant profession-specific services question provided in Sections A–J.

Do not display this question twice if it is already included within the profession-specific questionnaire.

For "Other medical professional", display:

- Personal Self Assessment tax returns
- Limited company accounts and Corporation Tax
- Business accounting
- Bookkeeping and Making Tax Digital
- Payroll
- NHS pension taxation
- Tax planning and advice
- Starting a new business or private practice
- Changing accountants
- Other – please specify
- Unsure – I would appreciate some guidance

## U3. Do you currently have an accountant?

Selection type: Single selection

Required: Yes

Options:

- Yes – I am considering changing accountants
- Yes – but I need additional specialist support
- No – I currently manage my own tax and accounting affairs
- No – this is my first time looking for an accountant

## U4. What has prompted you to get in touch with us?

Selection type: Multiple selection

Required: Yes

Options:

- I am looking for an accountant who specialises in medical professionals
- I am not receiving enough advice or support from my current accountant
- My financial or professional circumstances have changed
- I want to ensure I am managing my tax affairs efficiently
- I need help with a specific tax, accounting or NHS pension issue
- I am starting private practice, locum work or a new business
- I am comparing accountants and their services
- Other – please specify

Where the prospect has indicated that they do not currently have an accountant, hide the option relating to dissatisfaction with their current accountant.

## U5. Have you reviewed our pricing or obtained a quote through our website?

Selection type: Single selection

Required: Yes

Options:

- Yes – I have received a quote and would like to discuss the next steps
- Yes – I have reviewed the pricing but have some questions
- Not yet – I will review the pricing before our meeting
- No – I am unsure which services I need and would appreciate some guidance

Display the following supporting text:

"If you already know which services you require, you can obtain a tailored quote through our website without booking a call."

Include a secondary "Get a Quote" button linking to the existing or forthcoming SIAL Accountants Get a Quote facility.

Conditional behaviour:

- If the prospect has already generated a quote, retrieve or associate their existing quote reference where possible.
- If the prospect has not reviewed pricing, encourage them to do so without preventing them from continuing to book a meeting.
- If the prospect is unsure which services they require, allow them to continue without obtaining a quote.
- If the pricing facility has not yet been launched, allow this question and its associated functionality to be disabled through configuration.

## U6. What are you hoping to achieve from our initial meeting?

Selection type: Single selection

Required: Yes

Options:

- Discuss appointing SIAL Accountants as my accountant
- Discuss switching from my current accountant
- Discuss engaging you for a specific piece of work
- Understand which accounting or tax services I need
- Obtain an idea of your fees and compare my options
- Receive advice on a specific tax or NHS pension question

Conditional behaviour:

If the prospect selects "Obtain an idea of your fees and compare my options", display:

"If your main objective is to obtain an idea of our fees, you can use our Get a Quote facility to receive a tailored fee proposal based on the services you require."

Display a Get a Quote button while allowing the prospect to continue with the enquiry.

If the prospect selects "Receive advice on a specific tax or NHS pension question", display:

"Our free discovery calls are designed to understand your requirements and discuss how we can support you. If you require personalised technical advice on a specific tax or NHS pension matter, we can arrange a dedicated specialist consultation. Our team will confirm the scope and applicable fee before proceeding."

Do not automatically reject these prospects. Flag the enquiry internally as a potential specialist advisory consultation.

## U7. If we are a good fit for your requirements, when would you ideally like to get started?

Selection type: Single selection

Required: Yes

Options:

- As soon as possible
- Within the next week
- Within the next month
- Within the next three months
- At a later date – I am currently exploring my options

Do not automatically reject prospects based on their timeframe.

## U8. Please briefly tell us about your circumstances and anything you would particularly like to discuss.

Selection type: Free-text area

Required: Yes, configurable to optional

Supporting text:

"A brief summary will help us prepare for your meeting and make the best use of our time together."

Use a profession-specific placeholder where possible.

Example for hospital consultants:

"For example, I am an NHS consultant starting private practice, and I would like help deciding whether to operate through a limited company."

Do not request annual income, turnover, National Insurance numbers, UTR numbers or other sensitive financial information within this question.

## U9. How did you hear about SIAL Accountants?

Selection type: Single selection

Required: Yes

Options:

- Google search
- Medics' Money
- Recommendation from a colleague, friend or family member
- Recommendation from an existing SIAL Accountants client
- LinkedIn
- Facebook or Instagram
- Webinar, seminar or professional event
- AI search tools, e.g. ChatGPT
- Other – please specify

Conditional fields:

If a recommendation option is selected, display:

"Who recommended SIAL Accountants to you?"

Selection type: Short free-text input

Required: No

If the prospect selects Other, display:

"Please tell us how you heard about us."

Selection type: Short free-text input

Required: No

Where a reliable marketing source has already been captured, retain that information and avoid unnecessarily asking the prospect to provide it again.

---

# 4. Profession-specific questionnaires

Display only the relevant section based on the profession selected in Universal Question U1.

# SECTION A – Hospital consultants (NHS and private work)

## A1. Which of the following income sources apply to you?

Selection type: Multiple selection

Required: Yes

Options:

- NHS employment
- Private clinical practice
- Medico-legal work
- Teaching, training or consultancy
- Additional locum or waiting-list work
- Limited company income
- Rental property income
- Other income – please specify

## A2. Do you currently undertake private medical work?

Selection type: Single selection

Required: Yes

Options:

- Yes – as a self-employed individual
- Yes – through a limited company
- Yes – through another arrangement
- Not yet, but I am planning to start
- No – I currently undertake NHS work only

If the prospect selects limited company, optionally display:

"What is the name of your limited company?"

Selection type: Short free-text input

Required: No

## A3. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Personal Self Assessment tax returns
- Setting up a private medical practice
- Choosing between self-employment and a limited company
- Existing limited company accounts and tax returns
- Tax-efficient extraction of company profits
- Family and household tax planning
- NHS pension annual allowance and tapered annual allowance
- McCloud remedy and pension tax calculations
- Scheme Pays applications
- Managing the £100,000 income threshold and childcare eligibility
- Tax implications of retirement or retire-and-return
- Rental property and additional income
- HMRC enquiries or outstanding tax returns
- Ongoing proactive tax and accounting advice
- Other – please specify
- Unsure – I would appreciate some guidance

## Additional optional consultant questions

### A4. Have you recently started or are you planning to start private practice?

Selection type: Single selection

Required: No

Options:

- Yes – I have recently started private practice
- Yes – I am planning to start private practice
- I already have an established private practice
- No – I have no current plans to undertake private practice
- I am currently exploring my options

### A5. Do you have any concerns about your NHS pension tax position?

Selection type: Multiple selection

Required: No

Options:

- Annual allowance tax charges
- Tapered annual allowance
- McCloud remedy
- Scheme Pays
- Pension savings statements
- Retirement or retire-and-return
- Outstanding pension tax calculations
- I am unsure whether I have any pension tax issues
- No current concerns
- Other – please specify

### A6. Do you have an existing limited company that requires accounting support?

Selection type: Single selection

Required: No

Options:

- Yes – I require ongoing accounting and tax support
- Yes – but I already have an accountant for the company
- Yes – I require advice on a specific company matter
- No – but I am considering setting up a limited company
- No – not applicable

### A7. Are you looking for advice on restructuring your existing business?

Selection type: Single selection

Required: No

Options:

- Yes
- No
- Possibly – I would like to understand my options
- Not applicable

### A8. What is your medical specialty?

Selection type: Short free-text input

Required: No

Placeholder:

"For example, cardiology, dermatology, radiology, anaesthetics or orthopaedics."

---

# SECTION B – Salaried GPs

## B1. Which of the following best describes your current working arrangements?

Selection type: Multiple selection

Required: Yes

Options:

- Salaried GP at one practice
- Salaried GP at multiple practices
- Salaried GP with additional locum work
- Out-of-hours or extended-access work
- Private GP work
- Recently qualified GP
- Planning to become a GP partner
- Other – please specify

## B2. Are your NHS Type 2 pension forms up to date?

Selection type: Single selection

Required: Yes

Options:

- Yes
- No – I have outstanding years
- I am unsure
- I have never submitted a Type 2 form
- Not applicable to my circumstances

If the prospect selects outstanding years, optionally display:

"Which pension years are outstanding, if known?"

Selection type: Short free-text input

Required: No

## B3. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Personal tax returns
- NHS Type 2 pension forms
- Outstanding pension forms or missing pension records
- PCSE pension contribution discrepancies
- Locum and additional income
- Tax codes and PAYE overpayments
- Claiming professional expenses
- NHS pension annual allowance and McCloud remedy
- Limited company or private practice advice
- Tax-Free Childcare and family tax planning
- Rental property income
- General tax planning and ongoing accounting support
- Other – please specify
- Unsure – I would appreciate some guidance

---

# SECTION C – Locum GPs

## C1. How do you currently undertake your locum work?

Selection type: Multiple selection

Required: Yes

Options:

- Self-employed – invoicing GP practices directly
- Through a limited company
- Through a locum agency
- Through PAYE or an umbrella company
- Alongside a salaried GP role
- I am planning to start locum work
- Other arrangements – please specify

If the prospect selects limited company, optionally display:

"What is the name of your limited company?"

Selection type: Short free-text input

Required: No

## C2. Do you contribute to the NHS pension scheme through your locum work?

Selection type: Single selection

Required: Yes

Options:

- Yes
- No
- I am unsure about my eligibility
- I need help with my pension records or forms
- Not applicable

## C3. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Self Assessment tax returns
- Starting self-employment as a locum GP
- Limited company versus self-employment
- Claiming locum expenses and mileage
- NHS Locum Forms A and B
- Type 2 pension forms, where applicable
- Outstanding NHS pension records
- IR35 and employment status
- Making Tax Digital and bookkeeping
- Tax planning and managing payments on account
- Additional private or rental income
- Ongoing accounting and tax support
- Other – please specify
- Unsure – I would appreciate some guidance

Do not assume that every locum GP requires a Type 2 pension form.

---

# SECTION D – GP partners (personal accounting and tax)

This section applies to GP partners seeking support with their own personal accounting, taxation and NHS pension affairs rather than appointing an accountant for the entire practice.

## D1. Which best describes your current circumstances?

Selection type: Multiple selection

Required: Yes

Options:

- Existing GP partner
- Recently joined a GP partnership
- Considering becoming a GP partner
- Planning to leave a GP partnership
- Planning retirement
- Partner in more than one practice
- Other – please specify

## D2. Who currently prepares your personal tax return and pension certificates?

Selection type: Single selection

Required: Yes

Options:

- My practice's accountant
- My own separate accountant
- I prepare them myself
- I do not currently have arrangements in place
- I am unsure

## D3. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Personal Self Assessment tax returns
- GP partnership income and personal tax planning
- Type 1 NHS pension certificates
- Outstanding pension certificates
- NHS pension annual allowance
- McCloud remedy
- Scheme Pays applications
- Joining or leaving a GP partnership
- Surgery premises ownership and related tax matters
- Additional private or locum income
- Family tax planning
- Retirement-related tax planning
- Other – please specify
- Unsure – I would appreciate some guidance

---

# SECTION E – GP practices

This section applies to enquiries made on behalf of an entire GP practice or partnership.

## E1. What is your role within the practice?

Selection type: Single selection

Required: Yes

Options:

- GP partner
- Managing or senior partner
- Practice manager
- Finance manager
- Other authorised representative

## E2. Please tell us about your practice.

Display the following individual fields:

### E2.1. Practice name

Selection type: Short free-text input

Required: Yes

### E2.2. Number of GP partners

Selection type: Numeric input

Required: Yes

Allow zero where applicable, for example, certain non-partnership practice structures.

### E2.3. Number of practice sites

Selection type: Numeric input

Required: No

### E2.4. Approximate patient list size

Selection type: Numeric input

Required: No

### E2.5. Which type of NHS contract does your practice hold?

Selection type: Single selection

Required: No

Options:

- General Medical Services (GMS)
- Personal Medical Services (PMS)
- Alternative Provider Medical Services (APMS)
- Other contract arrangement
- Unsure

## E3. What services are you looking for?

Selection type: Multiple selection

Required: Yes

Options:

- Annual practice accounts and partnership tax returns
- Partners' personal tax returns
- Type 1 NHS pension certificates
- Annual pension estimates and contribution reconciliations
- Bookkeeping and cloud accounting
- Payroll and workplace pensions
- Management accounts and financial reporting
- Practice benchmarking and profitability reviews
- Partners' drawings and profit allocations
- NHS income and funding reconciliations
- Joining or leaving partners
- Surgery premises and property matters
- PCN accounting and financial support
- Review of existing accounting arrangements
- Full outsourced accounting service
- Other – please specify
- Unsure – we would appreciate some guidance

## E4. Which accounting software does your practice currently use?

Selection type: Single selection

Required: No

Options:

- Xero
- QuickBooks
- Sage
- Excel or spreadsheets
- Other software – please specify
- Unsure

## E5. What is the main reason you are considering a new accountant?

Selection type: Multiple selection

Required: Yes, where applicable

Options:

- We need a specialist medical accountant
- We are not receiving sufficient proactive advice
- We have concerns about the accuracy or timeliness of our accounts
- We need more support with NHS pensions
- We want to improve our financial reporting and profitability
- Our current accountant is retiring or withdrawing their services
- We are reviewing our accounting costs
- Other – please specify

This question overlaps with Universal Question U4.

For GP practice prospects, use E5 instead of U4. Do not ask both questions.

Hide options relating to an existing accountant where the prospect has indicated that the practice does not currently have an accountant.

---

# SECTION F – Hospital doctors, specialty doctors and SAS doctors

## F1. Which income sources currently apply to you?

Selection type: Multiple selection

Required: Yes

Options:

- NHS employment
- Employment with more than one hospital or organisation
- Additional locum or bank shifts
- Private medical work
- Self-employed income
- Rental property income
- Other income – please specify

## F2. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Personal tax returns
- Tax code reviews and PAYE overpayments
- Claiming professional subscriptions and expenses
- Additional locum income
- NHS pension annual allowance
- McCloud remedy
- Limited company advice
- Student loan repayment and tax issues
- Tax-Free Childcare eligibility
- Rental income
- General tax planning
- Other – please specify
- Unsure – I would appreciate some guidance

---

# SECTION G – Early-career doctors, registrars and foundation doctors

## G1. What stage of your medical career are you currently at?

Selection type: Single selection

Required: Yes

Options:

- Foundation doctor – FY1 or FY2
- Core trainee
- Specialty registrar
- GP trainee
- Clinical fellow
- Recently qualified GP or consultant
- Other – please specify

## G2. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Understanding whether I need to submit a tax return
- Preparing my first tax return
- Claiming tax relief on professional fees
- Claiming eligible examination and training expenses
- Tax codes and PAYE refunds
- Additional locum or bank work
- Student loan repayment issues
- Starting self-employment
- Moving overseas or returning to the UK
- Rental property income
- General tax and accounting support
- Other – please specify
- Unsure – I would appreciate some guidance

---

# SECTION H – Hospital locum doctors

## H1. How are you currently paid for your locum work?

Selection type: Multiple selection

Required: Yes

Options:

- Directly through NHS payroll or staff bank
- Through an agency using PAYE
- Through an umbrella company
- Through my own limited company
- As a self-employed individual
- A combination of the above
- I am planning to start locum work

If the prospect selects limited company, optionally display:

"What is the name of your limited company?"

Selection type: Short free-text input

Required: No

## H2. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Personal tax returns
- Limited company accounts
- Understanding my employment status
- IR35 and off-payroll working
- Claiming eligible travel and professional expenses
- Multiple employment tax codes
- NHS pension taxation
- Bookkeeping and Making Tax Digital
- Tax planning for locum income
- Starting private medical work
- Other – please specify
- Unsure – I would appreciate some guidance

---

# SECTION I – Private medical consultants and private clinics

## I1. How is your private medical practice currently structured?

Selection type: Single selection

Required: Yes

Options:

- Sole trader
- Limited company
- Partnership or LLP
- Group of companies
- Not yet established
- Unsure

If the prospect selects limited company, partnership, LLP or group of companies, optionally display:

"What is the name of your business or company?"

Selection type: Short free-text input

Required: No

## I2. What stage is your business currently at?

Selection type: Single selection

Required: Yes

Options:

- Planning to start private practice
- Recently established
- Established and growing
- Expanding into additional clinics or services
- Considering restructuring
- Planning to sell or retire

## I3. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Setting up a private medical business
- Limited company formation
- Annual accounts and Corporation Tax
- Personal tax returns
- Bookkeeping and management accounts
- Payroll and staff pensions
- VAT treatment of medical and non-medical services
- Salary, dividends and profit extraction
- Family shareholding and tax planning
- Business restructuring or holding company arrangements
- Business growth and financial planning
- Changing accountants
- Other – please specify
- Unsure – I would appreciate some guidance

---

# SECTION J – Primary Care Networks and GP federations

## J1. Which type of organisation do you represent?

Selection type: Single selection

Required: Yes

Options:

- Primary Care Network
- Incorporated PCN
- GP federation
- Other primary care organisation

Display an additional optional field:

"What is the name of your organisation?"

Selection type: Short free-text input

Required: No

## J2. What is your role?

Selection type: Single selection

Required: Yes

Options:

- Clinical director
- PCN manager
- Finance manager
- Director
- GP partner
- Other – please specify

## J3. What would you like our help with?

Selection type: Multiple selection

Required: Yes

Options:

- Annual accounts and tax compliance
- PCN incorporation and business structure
- NHS funding and expenditure reconciliations
- ARRS funding and financial reporting
- Management accounts
- Bookkeeping
- Payroll and pensions
- VAT and tax compliance
- Financial reporting to member practices
- Budgeting and forecasting
- Full outsourced finance function
- Other – please specify
- Unsure – we would appreciate some guidance

---

# 5. Additional optional universal question

Create the following question as an optional, configurable universal question. It should be possible to enable or disable it without changing the main form implementation.

## U10. What matters most to you when choosing an accountant?

Selection type: Multiple selection

Required: No

Options:

- Specialist knowledge of the medical profession
- Proactive tax planning and advice
- Experience with NHS pensions
- Clear communication and responsiveness
- Taking care of all my accounting requirements
- Transparent and predictable fees
- Competitive pricing
- Other – please specify

---

# 6. Recommended form structure

Organise the questionnaire into logical stages.

## Step 1 – About you

Display:

- U1 – Which best describes you?
- Relevant profession-specific questions concerning their professional circumstances, income sources, working arrangements or business structure.

## Step 2 – How can we help?

Display:

- Relevant profession-specific services question, which fulfils U2.
- U3 – Do you currently have an accountant?
- U4 – What has prompted you to get in touch with us?
- E5 instead of U4 for GP practice enquiries.
- U10 – What matters most to you when choosing an accountant? Only if enabled.

## Step 3 – Your requirements and next steps

Display:

- U6 – What are you hoping to achieve from our initial meeting?
- U5 – Have you reviewed our pricing or obtained a quote through our website?
- U7 – When would you ideally like to get started?
- U8 – Please briefly tell us about your circumstances and anything you would particularly like to discuss.

## Step 4 – Contact details and booking

Display:

- First name
- Last name
- Email address
- Telephone number, preferably optional unless required by the existing booking process
- U9 – How did you hear about SIAL Accountants?
- Relevant existing privacy and consent information
- Continue to booking or the appropriate next step

If contact information has already been collected, do not ask for it again.

---

# 7. Conditional visibility and duplicate question handling

Implement the following rules:

1. Only display profession-specific questions relevant to the selected profession.

2. Do not duplicate the universal services question U2 and the relevant profession-specific services question.

Use the following mapping:

- Hospital consultants: A3
- Salaried GPs: B3
- Locum GPs: C3
- GP partners: D3
- GP practices: E3
- Hospital doctors: F2
- Early-career doctors: G2
- Hospital locum doctors: H2
- Private medical consultants and clinics: I3
- PCNs and GP federations: J3

3. Use E5 instead of U4 for GP practice enquiries.

4. Only display limited company name fields where relevant.

5. Only display outstanding pension year fields when the prospect indicates that pension forms are outstanding.

6. Additional consultant questions A4–A8 should be optional and individually configurable.

7. Avoid asking additional consultant questions where the answer is already established by A1, A2 or A3.

8. If the prospect has already obtained a quote, retrieve existing information wherever possible rather than asking them to select their services again.

9. Display follow-up text fields when Other is selected.

10. Do not display sensitive financial information fields as part of this initial qualification process.

11. Allow prospects who are unsure about their requirements to continue with their enquiry.

12. Ensure business-related questions use appropriate language, such as "we", "our practice" or "our organisation", where the prospect is acting on behalf of a business rather than as an individual.

---

# 8. Get a Quote integration

The questionnaire should support integration with the SIAL Accountants Get a Quote facility.

There are three main prospect journeys.

## Journey 1 – Prospect has already obtained a quote

Where possible:

- Retrieve their existing quote reference.
- Retrieve their selected profession.
- Retrieve their selected services.
- Retrieve their contact details.
- Associate their discovery call with their existing quote.
- Avoid requesting duplicate information.
- Allow them to discuss the quote or proceeding with their engagement.

## Journey 2 – Prospect knows their requirements but has not obtained a quote

Display a polite invitation to obtain a tailored quote.

Suggested wording:

"Already know which services you need? You can obtain a tailored fee proposal through our Get a Quote facility without waiting for a meeting."

Provide a Get a Quote button and allow the prospect to continue booking if they prefer.

## Journey 3 – Prospect is unsure which services they require

Allow the prospect to complete the questionnaire and continue to a discovery call without requiring them to obtain a quote first.

Do not make obtaining a quote compulsory.

---

# 9. Discovery call introduction

Display the following introductory wording at an appropriate point before the prospect completes their questionnaire.

**Free Discovery Call – Medical Professionals**

"This introductory meeting is an opportunity for us to understand your circumstances, discuss your accounting and tax requirements, and explore how SIAL Accountants can support you.

We will explain our services, discuss the most suitable options for your circumstances and outline the next steps if you decide to work with us.

If you already know which services you require, you can obtain a tailored fee proposal through our Get a Quote facility without booking a meeting.

Please note that this is an introductory meeting rather than a detailed tax or NHS pension advisory session. If you require personalised technical advice, we can arrange a separate specialist consultation."

If the Get a Quote facility is not yet active, hide the relevant paragraph until it is available.

---

# 10. Data storage and integrations

Ensure that all completed questionnaires capture structured information suitable for future integration with our CRM, Calendly and internal systems.

The submitted data should include:

- Prospect name
- Email address
- Telephone number
- Selected profession
- Business or organisation name, where applicable
- Profession-specific circumstances
- Selected services
- Current accountant status
- Motivation for contacting SIAL Accountants
- Primary meeting objective
- Pricing review status
- Existing quote reference, where applicable
- Preferred engagement timeframe
- Additional circumstances and comments
- Referral or marketing source
- Referrer name, where provided
- All applicable profession-specific question responses
- Submission date and time
- Booking reference, where available

Use stable, unique field identifiers, for example:

- medical_profession
- income_sources
- working_arrangements
- services_required
- current_accountant_status
- enquiry_motivation
- meeting_objective
- pricing_review_status
- quote_reference
- engagement_timeframe
- additional_circumstances
- marketing_source
- referral_name

Do not transmit confidential questionnaire answers through public URL query parameters.

Preserve existing authentication, privacy, security and data handling requirements.

---

# 11. Internal prospect classification

Prepare the submitted information so that the prospect can be internally classified into one or more of the following categories:

- Looking to appoint an accountant
- Looking to change accountants
- Looking for additional specialist services
- Looking for a one-off engagement
- Looking for pricing information
- Looking for personalised technical advice
- Requires guidance on service selection
- Ready to proceed
- Exploring future options
- Potential medical business engagement

These classifications should be available internally and should not be presented as a score or judgement to the prospect.

Do not automatically reject or prevent prospects from booking solely because they are comparing prices, exploring their options or have not reviewed our pricing.

---

# 12. Implementation and testing requirements

Before making changes, review the existing project structure, current forms, sector-selection functionality, routing, state management, reusable components, database structure and available integrations.

Implement these questionnaires within the existing application rather than unnecessarily rebuilding unrelated functionality.

Use reusable, configuration-driven form components wherever possible so that additional sectors, questions and answer options can be introduced in the future.

Test each of the following profession routes independently:

- Hospital consultants
- Salaried GPs
- Locum GPs
- GP partners
- GP practices
- Hospital doctors
- Early-career doctors
- Hospital locum doctors
- Private medical consultants and clinics
- PCNs and GP federations
- Other medical professionals

Also test:

- Switching professions midway through the questionnaire.
- Required field validation.
- Multiple-selection questions.
- Single-selection questions.
- Conditional follow-up fields.
- Other answer fields.
- Back and next navigation.
- Mobile and desktop responsiveness.
- Existing quote retrieval, where supported.
- Prospects without an existing quote.
- Prospects requesting specialist advice.
- Form submission and data persistence.
- CRM and Calendly integration, where currently supported.
- Prevention of duplicate questions.
- Prevention of irrelevant hidden answers being submitted.
- Existing non-medical sector functionality remaining unaffected.

Do not remove, redesign or modify existing unrelated functionality without a clear technical reason.

Where an integration or feature is not currently available, implement a suitable configuration or integration interface and clearly identify what still needs to be connected. Do not claim that an integration is working unless it has been implemented and tested.

Following implementation, provide a summary of:

- Files and components created or modified.
- Questions and conditional logic implemented.
- Data storage changes.
- Integrations completed.
- Tests performed.
- Any outstanding requirements or limitations.

The final result should provide a professional, intelligent and scalable medical prospect qualification questionnaire that helps SIAL Accountants understand prospective clients, improve the quality of discovery calls and support the future Get a Quote and client onboarding journey.