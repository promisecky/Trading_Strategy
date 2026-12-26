import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  EtfCategoriesQuery,
  EtfCategoryAgentChange,
  EtfCategoryAgentChatRequest,
  EtfCategoryAssociationInput,
  EtfCategoryOptionInput,
  EtfCategoryOptionKind,
  EtfBoardValue,
  EtfIndustryExposuresQuery,
} from '@pentad/api/types';
import {
  applyCategoryAgentChanges,
  chatCategoryAgent,
  createCategoryOption,
  deleteCategoryAssociation,
  deleteCategoryOption,
  fetchCategoryAgentConfig,
  fetchEtfCategories,
  fetchIndustryExposures,
  saveBoardIndustries,
  saveCategoryAssociation,
  saveIndustryExposures,
  updateCategoryOption,
} from '@pentad/api/client';

export function useEtfCategories(params: EtfCategoriesQuery) {
  return useQuery({
    queryKey: ['etf-categories', params],
    queryFn: () => fetchEtfCategories(params),
    placeholderData: (previous) => previous,
    staleTime: 30_000,
  });
}

export function useIndustryExposures(params: EtfIndustryExposuresQuery) {
  return useQuery({
    queryKey: ['etf-industry-exposures', params],
    queryFn: () => fetchIndustryExposures(params),
    placeholderData: (previous) => previous,
    staleTime: 30_000,
  });
}

function useInvalidateClassification() {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['etf-categories'] }),
      queryClient.invalidateQueries({ queryKey: ['etf-industry-exposures'] }),
      queryClient.invalidateQueries({ queryKey: ['etf-category-agent-config'] }),
      queryClient.invalidateQueries({ queryKey: ['etfs'] }),
    ]);
  };
}

export function useSaveCategoryAssociation() {
  const invalidate = useInvalidateClassification();
  return useMutation({
    mutationFn: (payload: EtfCategoryAssociationInput) => saveCategoryAssociation(payload),
    onSuccess: invalidate,
  });
}

export function useDeleteCategoryAssociation() {
  const invalidate = useInvalidateClassification();
  return useMutation({
    mutationFn: (code: string) => deleteCategoryAssociation(code),
    onSuccess: invalidate,
  });
}

export function useSaveIndustryExposures() {
  const invalidate = useInvalidateClassification();
  return useMutation({
    mutationFn: (params: { code: string; exposures: Array<{ industry: string; weight: number }> }) =>
      saveIndustryExposures(params.code, params.exposures),
    onSuccess: invalidate,
  });
}

export function useCreateCategoryOption() {
  const invalidate = useInvalidateClassification();
  return useMutation({
    mutationFn: (params: { kind: EtfCategoryOptionKind; payload: EtfCategoryOptionInput }) =>
      createCategoryOption(params.kind, params.payload),
    onSuccess: invalidate,
  });
}

export function useUpdateCategoryOption() {
  const invalidate = useInvalidateClassification();
  return useMutation({
    mutationFn: (params: {
      kind: EtfCategoryOptionKind;
      value: string;
      payload: EtfCategoryOptionInput;
    }) => updateCategoryOption(params.kind, params.value, params.payload),
    onSuccess: invalidate,
  });
}

export function useDeleteCategoryOption() {
  const invalidate = useInvalidateClassification();
  return useMutation({
    mutationFn: (params: { kind: EtfCategoryOptionKind; value: string }) =>
      deleteCategoryOption(params.kind, params.value),
    onSuccess: invalidate,
  });
}

export function useSaveBoardIndustries() {
  const invalidate = useInvalidateClassification();
  return useMutation({
    mutationFn: (params: { board: EtfBoardValue; industries: string[] }) =>
      saveBoardIndustries(params.board, params.industries),
    onSuccess: invalidate,
  });
}

export function useCategoryAgentConfig() {
  return useQuery({
    queryKey: ['etf-category-agent-config'],
    queryFn: fetchCategoryAgentConfig,
    staleTime: 60_000,
  });
}

export function useChatCategoryAgent() {
  return useMutation({
    mutationFn: (payload: EtfCategoryAgentChatRequest) => chatCategoryAgent(payload),
  });
}

export function useApplyCategoryAgentChanges() {
  const invalidate = useInvalidateClassification();
  return useMutation({
    mutationFn: (changes: EtfCategoryAgentChange[]) => applyCategoryAgentChanges(changes),
    onSuccess: invalidate,
  });
}
