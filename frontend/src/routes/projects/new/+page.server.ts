import type { PageServerLoad } from './$types';
export const load: PageServerLoad = async ({ parent }) => {
  const data = await parent();
  return {
    providers: data.settingsProviders,
    providerLoadError: data.loadError,
    searchSettings: data.searchSettings,
  };
};
