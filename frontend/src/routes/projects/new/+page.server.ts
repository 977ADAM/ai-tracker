import type { PageServerLoad } from './$types';
export const load: PageServerLoad = async ({ parent }) => {
  const data = await parent();
  return { providers: data.providers, searchSettings: data.searchSettings };
};
