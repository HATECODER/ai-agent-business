/**
 * Public landing page copy in English and Bangla. Claims here must stay true to the product:
 * no testimonials, customer logos, prices or numbers that are not facts about BizPilot itself.
 */
export type Lang = "en" | "bn";

export interface LandingCopy {
  nav: { how: string; agents: string; safety: string; faq: string; signIn: string; start: string; language: string };
  hero: { eyebrow: string; title: string; accent: string; sub: string; primary: string; secondary: string; note: string; customer: string; customerLink: string };
  demo: { label: string; question: string; answerTitle: string; lines: string[]; proposal: string; approve: string; reject: string; by: string };
  steps: { title: string; sub: string; items: { title: string; body: string }[] };
  agents: { title: string; sub: string; groups: { name: string; blurb: string; items: string[] }[]; draftsOnly: string };
  local: { title: string; sub: string; items: { title: string; body: string }[] };
  trust: { title: string; items: { title: string; body: string }[] };
  faq: { title: string; items: { q: string; a: string }[] };
  cta: { title: string; sub: string; button: string };
  footer: { line: string };
}

const AGENT_NAMES = {
  growth: ["Marketing", "Social Media", "Content", "Campaign", "SEO", "Ads"],
  operations: ["Inventory", "Procurement", "Appointment", "Task Manager", "Workflow", "Employee Assistant"],
  finance: ["Finance", "Cash Flow", "Invoice & Payment", "HR", "Recruitment", "Employee Performance"],
};

export const LANDING_COPY: Record<Lang, LandingCopy> = {
  en: {
    nav: { how: "How it works", agents: "Agents", safety: "Safety", faq: "FAQ", signIn: "Sign in", start: "Get started", language: "Language" },
    hero: {
      eyebrow: "AI business team for Bangladeshi shops",
      title: "Your shop’s AI team.",
      accent: "You stay in charge.",
      sub: "BizPilot’s 18 agents read your stock, sales and invoices, answer in English, বাংলা or Banglish, and prepare the work. Nothing changes until you approve it.",
      primary: "Get started",
      secondary: "Sign in",
      note: "Runs in your browser on phone, tablet or computer.",
      customer: "Buying from a shop?",
      customerLink: "Create a customer account",
    },
    demo: {
      label: "Example conversation",
      question: "Kon product er stock kom?",
      answerTitle: "3 items need restocking",
      lines: ["Kurti, Blue, M: 2 left", "Cotton Panjabi, Navy, L: out of stock", "Jamdani Saree, Red: 3 left"],
      proposal: "Create task: Restock Kurti Blue M",
      approve: "Approve",
      reject: "Reject",
      by: "Answered by Inventory Agent",
    },
    steps: {
      title: "AI proposes. You approve.",
      sub: "Three steps, every time. The AI never acts on its own.",
      items: [
        { title: "Ask in your own words", body: "Type the way you would ask your manager, in English, বাংলা or Banglish." },
        { title: "An agent checks your data", body: "The right agent reads your own stock, orders and invoices. Numbers come from your records, never from guesswork." },
        { title: "You approve, then it happens", body: "Tasks, stock changes and payment records arrive as approval cards. Approve or reject in one tap." },
      ],
    },
    agents: {
      title: "18 agents, three teams",
      sub: "Each agent does one job well and can only use the tools that job needs.",
      draftsOnly: "Marketing agents write drafts only. Nothing is posted for you.",
      groups: [
        { name: "Growth", blurb: "Campaign ideas, social posts, content and SEO drafts in your brand voice.", items: AGENT_NAMES.growth },
        { name: "Operations", blurb: "Stock alerts, restock suggestions, supplier purchase drafts, appointments, tasks and workflows.", items: AGENT_NAMES.operations },
        { name: "Finance & People", blurb: "Who owes you money, cash flow, invoices with pay links, leave and hiring drafts.", items: AGENT_NAMES.finance },
      ],
    },
    local: {
      title: "Made for how Bangladesh does business",
      sub: "Not a translated foreign tool: built around local shops from day one.",
      items: [
        { title: "বাংলা, Banglish, English", body: "Ask and get answers in the language you actually type." },
        { title: "Taka and Dhaka time", body: "Amounts in ৳ BDT; dates and reminders on Asia/Dhaka time." },
        { title: "bKash, Nagad, cash on delivery", body: "Share an invoice pay link. Customers pay you directly and you confirm the payment." },
        { title: "WhatsApp-ready reminders", body: "Payment reminders open in WhatsApp so you can send them yourself." },
      ],
    },
    trust: {
      title: "Safe by design",
      items: [
        { title: "Every change waits for approval", body: "Agents propose; a member with the right role decides." },
        { title: "Your data stays yours", body: "Each business is isolated in the database, with roles for every member." },
        { title: "BizPilot never moves money", body: "No payments, refunds, transfers or price changes. Ever." },
        { title: "Nothing is sent for you", body: "Posts and messages stay drafts until you share them." },
      ],
    },
    faq: {
      title: "Questions shop owners ask",
      items: [
        { q: "Can the AI change my prices or spend money?", a: "No. There are no tools for price changes, refunds, payments, purchases or ad spend. Agents can only propose tasks, drafts and records, and a person approves each one." },
        { q: "Where do the numbers come from?", a: "From your own records in BizPilot, calculated by the system. The AI explains them, but it never invents or calculates money, stock or dates." },
        { q: "Can my staff use it?", a: "Yes. Invite staff with their own role. Each role only sees and approves what it should." },
        { q: "Which languages work?", a: "English, বাংলা and Banglish, both for questions and answers." },
        { q: "Do my customers need an app to pay?", a: "No. They open the pay link in any browser and pay by bKash, Nagad or cash on delivery. You confirm the payment before it counts." },
        { q: "Do I need to install anything?", a: "No. BizPilot runs in the browser on your phone, tablet or computer." },
      ],
    },
    cta: { title: "Give your shop an AI team", sub: "Create your workspace in a minute, then invite your staff.", button: "Get started" },
    footer: { line: "BizPilot AI · AI proposes, you approve." },
  },
  bn: {
    nav: { how: "যেভাবে কাজ করে", agents: "এজেন্ট", safety: "নিরাপত্তা", faq: "প্রশ্নোত্তর", signIn: "সাইন ইন", start: "শুরু করুন", language: "ভাষা" },
    hero: {
      eyebrow: "বাংলাদেশি দোকানের জন্য এআই বিজনেস টিম",
      title: "আপনার দোকানের এআই টিম।",
      accent: "সিদ্ধান্ত থাকবে আপনার হাতে।",
      sub: "বিজপাইলটের ১৮টি এজেন্ট আপনার স্টক, বিক্রি আর ইনভয়েস দেখে বাংলা, ইংরেজি বা বাংলিশে উত্তর দেয় এবং কাজ গুছিয়ে দেয়। আপনি অনুমোদন না দেওয়া পর্যন্ত কিছুই বদলায় না।",
      primary: "শুরু করুন",
      secondary: "সাইন ইন",
      note: "ফোন, ট্যাবলেট বা কম্পিউটারের ব্রাউজারেই চলে।",
      customer: "দোকান থেকে কিনছেন?",
      customerLink: "কাস্টমার অ্যাকাউন্ট খুলুন",
    },
    demo: {
      label: "উদাহরণ কথোপকথন",
      question: "Kon product er stock kom?",
      answerTitle: "৩টি পণ্যের স্টক বাড়াতে হবে",
      lines: ["কুর্তি, নীল, M: আর ২টি আছে", "কটন পাঞ্জাবি, নেভি, L: স্টক শেষ", "জামদানি শাড়ি, লাল: আর ৩টি আছে"],
      proposal: "টাস্ক তৈরি: নীল কুর্তি M রিস্টক",
      approve: "অনুমোদন",
      reject: "বাতিল",
      by: "উত্তর দিয়েছে ইনভেন্টরি এজেন্ট",
    },
    steps: {
      title: "এআই প্রস্তাব দেয়। আপনি অনুমোদন দেন।",
      sub: "প্রতিবার তিনটি ধাপ। এআই নিজে থেকে কিছুই করে না।",
      items: [
        { title: "নিজের ভাষায় জিজ্ঞেস করুন", body: "ম্যানেজারকে যেভাবে জিজ্ঞেস করেন, সেভাবেই লিখুন: বাংলা, ইংরেজি বা বাংলিশে।" },
        { title: "এজেন্ট আপনার ডেটা দেখে", body: "সঠিক এজেন্ট আপনার নিজের স্টক, অর্ডার আর ইনভয়েস পড়ে। সংখ্যা আসে আপনার রেকর্ড থেকে, অনুমান থেকে নয়।" },
        { title: "আপনি অনুমোদন দিলে কাজ হয়", body: "টাস্ক, স্টক পরিবর্তন বা পেমেন্টের রেকর্ড আসে অনুমোদন কার্ড হিসেবে। এক ট্যাপে অনুমোদন বা বাতিল করুন।" },
      ],
    },
    agents: {
      title: "১৮টি এজেন্ট, তিনটি টিম",
      sub: "প্রতিটি এজেন্ট একটি কাজ ভালোভাবে করে এবং শুধু সেই কাজের টুলই ব্যবহার করতে পারে।",
      draftsOnly: "মার্কেটিং এজেন্টরা শুধু খসড়া লেখে। আপনার হয়ে কিছুই পোস্ট করে না।",
      groups: [
        { name: "গ্রোথ", blurb: "ক্যাম্পেইন আইডিয়া, সোশ্যাল পোস্ট, কনটেন্ট আর এসইও খসড়া, আপনার ব্র্যান্ডের ভাষায়।", items: AGENT_NAMES.growth },
        { name: "অপারেশনস", blurb: "স্টক অ্যালার্ট, রিস্টকের পরামর্শ, সাপ্লায়ার অর্ডারের খসড়া, অ্যাপয়েন্টমেন্ট, টাস্ক আর ওয়ার্কফ্লো।", items: AGENT_NAMES.operations },
        { name: "ফাইন্যান্স ও পিপল", blurb: "কার কাছে কত টাকা পাওনা, ক্যাশ ফ্লো, পে-লিংকসহ ইনভয়েস, ছুটি আর নিয়োগের খসড়া।", items: AGENT_NAMES.finance },
      ],
    },
    local: {
      title: "বাংলাদেশের ব্যবসার ধরন মাথায় রেখে তৈরি",
      sub: "অনুবাদ করা বিদেশি টুল নয়: শুরু থেকেই দেশি দোকানের জন্য বানানো।",
      items: [
        { title: "বাংলা, Banglish, English", body: "যে ভাষায় আপনি লেখেন, সেই ভাষাতেই প্রশ্ন আর উত্তর।" },
        { title: "টাকা আর ঢাকার সময়", body: "সব অঙ্ক ৳ টাকায়; তারিখ আর রিমাইন্ডার ঢাকার সময়ে।" },
        { title: "বিকাশ, নগদ, ক্যাশ অন ডেলিভারি", body: "ইনভয়েসের পে-লিংক পাঠান। কাস্টমার সরাসরি আপনাকে টাকা দেয়, আপনি পেমেন্ট নিশ্চিত করেন।" },
        { title: "হোয়াটসঅ্যাপে রিমাইন্ডার", body: "পেমেন্ট রিমাইন্ডার হোয়াটসঅ্যাপে খোলে, পাঠান আপনি নিজেই।" },
      ],
    },
    trust: {
      title: "নিরাপত্তা শুরু থেকেই",
      items: [
        { title: "প্রতিটি পরিবর্তন অনুমোদনের অপেক্ষায়", body: "এজেন্ট প্রস্তাব দেয়; সঠিক দায়িত্বের সদস্য সিদ্ধান্ত নেন।" },
        { title: "আপনার ডেটা আপনারই", body: "প্রতিটি ব্যবসার ডেটা ডাটাবেসে আলাদা রাখা, প্রত্যেক সদস্যের আলাদা রোল।" },
        { title: "বিজপাইলট কখনো টাকা নাড়ায় না", body: "পেমেন্ট, রিফান্ড, ট্রান্সফার বা দাম পরিবর্তন: কখনোই না।" },
        { title: "আপনার হয়ে কিছু পাঠানো হয় না", body: "পোস্ট আর মেসেজ খসড়াই থাকে, যতক্ষণ না আপনি নিজে শেয়ার করেন।" },
      ],
    },
    faq: {
      title: "দোকানমালিকদের সাধারণ প্রশ্ন",
      items: [
        { q: "এআই কি আমার দাম বদলাতে বা টাকা খরচ করতে পারে?", a: "না। দাম পরিবর্তন, রিফান্ড, পেমেন্ট, কেনাকাটা বা বিজ্ঞাপনে খরচের কোনো টুলই নেই। এজেন্ট শুধু টাস্ক, খসড়া আর রেকর্ডের প্রস্তাব দিতে পারে, আর প্রতিটি একজন মানুষ অনুমোদন করেন।" },
        { q: "সংখ্যাগুলো কোথা থেকে আসে?", a: "বিজপাইলটে থাকা আপনার নিজের রেকর্ড থেকে, সিস্টেম হিসাব করে। এআই সেগুলো ব্যাখ্যা করে, কিন্তু টাকা, স্টক বা তারিখ কখনো বানায় বা হিসাব করে না।" },
        { q: "আমার স্টাফরা কি ব্যবহার করতে পারবে?", a: "হ্যাঁ। প্রত্যেক স্টাফকে আলাদা রোল দিয়ে আমন্ত্রণ জানান। প্রতিটি রোল শুধু নিজের প্রয়োজনীয় জিনিস দেখে ও অনুমোদন করে।" },
        { q: "কোন কোন ভাষায় কাজ করে?", a: "বাংলা, ইংরেজি আর বাংলিশ: প্রশ্ন আর উত্তর দুটোতেই।" },
        { q: "পেমেন্টের জন্য কাস্টমারের কি অ্যাপ লাগবে?", a: "না। যেকোনো ব্রাউজারে পে-লিংক খুলে বিকাশ, নগদ বা ক্যাশ অন ডেলিভারিতে পেমেন্ট করা যায়। আপনি নিশ্চিত করার পরই পেমেন্ট গণ্য হয়।" },
        { q: "কিছু কি ইনস্টল করতে হবে?", a: "না। বিজপাইলট আপনার ফোন, ট্যাবলেট বা কম্পিউটারের ব্রাউজারেই চলে।" },
      ],
    },
    cta: { title: "আপনার দোকানকে দিন একটি এআই টিম", sub: "এক মিনিটে ওয়ার্কস্পেস খুলুন, তারপর স্টাফদের আমন্ত্রণ জানান।", button: "শুরু করুন" },
    footer: { line: "বিজপাইলট এআই · এআই প্রস্তাব দেয়, আপনি অনুমোদন দেন।" },
  },
};
