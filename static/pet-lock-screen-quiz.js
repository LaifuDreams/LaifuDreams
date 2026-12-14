const artwork = {
  jean: "https://laifudreams.com/static/free-wallpapers/Jean-Pierre/Jean-Pierre-Phone-324x720.webp",
  bernie: "https://laifudreams.com/static/free-wallpapers/Bernie/Bernie-Phone-332x720.webp",
  ruxpin: "https://laifudreams.com/static/ruxpin-spotlight/ruxpin-cream-preview.jpg"
};

const personalities = {
  cozy: {
    name: "Cozy Couch Royalty",
    description: "Your pet rules the house from a blanket throne. They’ve never met a sunny spot they couldn’t improve by sitting in it.",
    style: "Warm Cream & Cinnamon",
    detail: "Try a soft cream backdrop, cinnamon accents, and a close-up portrait with room above those ears.",
    art: artwork.jean,
    icon: "👑",
    caption: "Illustrated example · Jean Pierre"
  },
  chaos: {
    name: "Certified Chaos Gremlin",
    description: "Your pet turns the smallest event into a household emergency. The emergency is usually snacks. Everyone is expected to participate.",
    style: "Confetti & Bright Blue",
    detail: "Give that big personality a bright backdrop, scattered paw prints, and one gloriously expressive pose.",
    art: artwork.bernie,
    icon: "⚡",
    caption: "Illustrated example · Bernie"
  },
  wild: {
    name: "Tiny Adventure Boss",
    description: "Your pet has a route, a mission, and several suspicious smells to investigate. You’re invited along in a strictly supporting role.",
    style: "Sage & Trail Mix",
    detail: "Picture a sage backdrop, little stars and winding paths, with your pet front and center.",
    icon: "⛺",
    caption: "Sage wallpaper concept"
  },
  velvet: {
    name: "Velvet Drama Icon",
    description: "Your pet can turn a missed cuddle into a three-act tragedy. One look from across the room and you’re already apologizing.",
    style: "Lilac & Moonlight",
    detail: "Try soft lilac, a few tiny stars, and a portrait that gives their best side all the spotlight.",
    icon: "🌙",
    caption: "Lilac wallpaper concept"
  }
};

const questions = [
  {
    text: "You open a bag of snacks. What happens next?",
    options: [
      ["chaos", "⚡", "They teleport into the room."],
      ["cozy", "👑", "They stay on the couch and expect delivery."],
      ["wild", "🔎", "They inspect the bag like it’s evidence."],
      ["velvet", "🎭", "They give you a look worthy of an award."]
    ]
  },
  {
    text: "What’s your pet’s ideal Saturday?",
    options: [
      ["wild", "🍃", "Explore somewhere they’ve never been."],
      ["velvet", "📸", "Find the best lighting and wait for admirers."],
      ["cozy", "☀️", "Move from the warm blanket to the sunbeam."],
      ["chaos", "🌀", "Start a game nobody agreed to play."]
    ]
  },
  {
    text: "You point your camera at them. What photo do you get?",
    options: [
      ["cozy", "💤", "Eyes closed. Perfect nap form."],
      ["chaos", "💨", "An unidentified blur with ears."],
      ["velvet", "✨", "A devastating over-the-shoulder glance."],
      ["wild", "🧭", "Their backside as they investigate something."]
    ]
  },
  {
    text: "They’ve just claimed your favorite seat. What’s their defense?",
    options: [
      ["velvet", "🪞", "“I think you’ll find this was always mine.”"],
      ["wild", "🗺️", "“I need a clear view of the next expedition.”"],
      ["chaos", "🎾", "“I dropped my toy here. Naturally, I live here now.”"],
      ["cozy", "🫖", "“You warmed it up for me. How thoughtful.”"]
    ]
  },
  {
    text: "Which lock screen would they choose for themselves?",
    options: [
      ["chaos", "🎉", "Bright blue, paw prints, and a little confetti."],
      ["velvet", "🌙", "Lilac skies, tiny stars, and a very flattering angle."],
      ["wild", "🏕️", "Sage green and room for a little adventure."],
      ["cozy", "🧸", "Warm cream, soft shapes, and cozy colors."]
    ]
  }
];

const byId = (id) => document.getElementById(id);
const choices = [];
const quiz = byId("quiz");
const answers = byId("answers");
const next = byId("next");
const back = byId("back");
const result = byId("result");
const phone = byId("phone");
const art = byId("art");
const fallback = byId("art-fallback");
let step = 0;
let match = "";

function showPreview(style, source, icon, caption) {
  phone.dataset.style = style;
  byId("layout").dataset.style = style;
  fallback.textContent = icon;
  byId("preview-caption").textContent = caption;
  art.hidden = true;
  phone.classList.remove("has-art");
  if (!source) {
    art.removeAttribute("src");
    return;
  }
  art.src = source;
  if (art.complete && art.naturalWidth) revealArtwork();
}

function revealArtwork() {
  if (!art.getAttribute("src")) return;
  art.hidden = false;
  phone.classList.add("has-art");
}

art.addEventListener("load", revealArtwork);

function renderQuestion(moveFocus = true) {
  const current = questions[step];
  byId("question").textContent = current.text;
  byId("counter").textContent = "Question " + (step + 1) + " of " + questions.length;
  byId("progress").value = step + 1;
  answers.replaceChildren();

  for (const [key, emoji, text] of current.options) {
    const label = document.createElement("label");
    label.className = "choice";
    const icon = document.createElement("span");
    icon.className = "choice-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = emoji;
    const copy = document.createElement("span");
    copy.textContent = text;
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "personality";
    radio.value = key;
    radio.checked = choices[step] === key;
    label.append(icon, copy, radio);
    answers.append(label);
  }

  back.hidden = step === 0;
  next.disabled = !choices[step];
  next.textContent = step === questions.length - 1 ? "Reveal my pet’s personality" : "Next question";
  if (moveFocus) byId("question").focus();
}

function getMatch(picks) {
  const scores = { cozy: 0, chaos: 0, wild: 0, velvet: 0 };
  for (const key of picks) scores[key] += 1;
  const highest = Math.max(...Object.values(scores));
  // Let the visitor’s wallpaper preference break a tie when it matches a top score.
  return [...picks].reverse().find((key) => scores[key] === highest);
}

function showResult() {
  match = getMatch(choices);
  const profile = personalities[match];
  byId("result-title").textContent = profile.name;
  byId("result-copy").textContent = profile.description;
  byId("style-name").textContent = profile.style;
  byId("style-copy").textContent = profile.detail;
  showPreview(match, profile.art, profile.icon, profile.caption);
  byId("layout").classList.add("is-result");
  quiz.hidden = true;
  result.hidden = false;
  byId("result-title").focus({ preventScroll: true });
  byId("layout").scrollIntoView({ block: "start" });
}

answers.addEventListener("change", (event) => {
  if (!event.target.matches('input[name="personality"]')) return;
  choices[step] = event.target.value;
  next.disabled = false;
});

quiz.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!choices[step]) return;
  if (step === questions.length - 1) {
    showResult();
    return;
  }
  step += 1;
  renderQuestion();
});

back.addEventListener("click", () => {
  if (step === 0) return;
  step -= 1;
  renderQuestion();
});

byId("restart").addEventListener("click", () => {
  choices.length = 0;
  step = 0;
  match = "";
  byId("share-status").textContent = "";
  byId("share-text").hidden = true;
  showPreview("cozy", artwork.ruxpin, "🐶", "Illustrated example · Ruxpin");
  byId("layout").classList.remove("is-result");
  result.hidden = true;
  quiz.hidden = false;
  renderQuestion();
});

byId("share").addEventListener("click", async () => {
  if (!match) return;
  const profile = personalities[match];
  const message = "My pet is " + profile.name + "! 🐾 " + profile.style + " is their lock screen style.";
  const url = /^https?:$/.test(location.protocol)
    ? location.origin + location.pathname
    : "https://laifudreams.com/";
  try {
    if (navigator.share) {
      await navigator.share({ title: "LaifuDreams Pet Personality Quiz", text: message, url });
      byId("share-status").textContent = "Result shared.";
      return;
    }
    await navigator.clipboard.writeText(message + " " + url);
    byId("share-status").textContent = "Result copied.";
  } catch (error) {
    if (error.name === "AbortError") return;
    const shareText = byId("share-text");
    shareText.value = message + " " + url;
    shareText.hidden = false;
    shareText.focus();
    shareText.select();
    byId("share-status").textContent = "Copy the selected text to share.";
  }
});

showPreview("cozy", artwork.ruxpin, "🐶", "Illustrated example · Ruxpin");
quiz.hidden = false;
renderQuestion(false);
