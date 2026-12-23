/** The name a researcher reads for the model the AI service reports. Made from the name's own form, so a new model needs
 * no change here: "claude-sonnet-5-6" reads "Claude Sonnet 5.6" and "gpt-6.1-sol" reads "GPT-6.1 Sol". A name of
 * another form is shown as it is. */
export function modelName(model: string): string {
  const claude = /^claude((?:-[a-z]+)+)((?:-\d{1,2})+)$/.exec(model);
  if (claude) return `Claude${words(claude[1])} ${claude[2].slice(1).replaceAll("-", ".")}`;
  const gpt = /^gpt-(\d+(?:\.\d+)?)((?:-[a-z]+)*)$/.exec(model);
  return gpt ? `GPT-${gpt[1]}${words(gpt[2])}` : model;
}

/** "-sonnet" → " Sonnet". */
const words = (text: string) => text.replace(/-([a-z])/g, (_, letter: string) => ` ${letter.toUpperCase()}`);
