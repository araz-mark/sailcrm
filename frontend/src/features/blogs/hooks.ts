import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createBlogPost,
  deleteBlogPost,
  getBlogPost,
  listBlogPosts,
  updateBlogPost,
} from '@/features/blogs/api'
import type { BlogListParams, BlogPostInput } from '@/features/blogs/types'

export const blogKeys = {
  all: ['blogs'] as const,
  list: (params: BlogListParams) => [...blogKeys.all, 'list', params] as const,
  detail: (id: string) => [...blogKeys.all, 'detail', id] as const,
}

export function useBlogPosts(params: BlogListParams) {
  return useQuery({
    queryKey: blogKeys.list(params),
    queryFn: () => listBlogPosts(params),
    placeholderData: keepPreviousData,
  })
}

export function useBlogPost(id?: string) {
  return useQuery({
    queryKey: blogKeys.detail(id ?? ''),
    queryFn: () => getBlogPost(id as string),
    enabled: Boolean(id),
  })
}

export function useCreateBlogPost() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (input: BlogPostInput) => createBlogPost(input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: blogKeys.all }),
  })
}

export function useUpdateBlogPost() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ id, input }: { id: string; input: BlogPostInput }) => updateBlogPost(id, input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: blogKeys.all }),
  })
}

export function useDeleteBlogPost() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (id: string) => deleteBlogPost(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: blogKeys.all }),
  })
}
