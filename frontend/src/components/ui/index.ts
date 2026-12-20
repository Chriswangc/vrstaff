/**
 * ============================================================
 * components/ui/index.ts — 页面模板原语的统一出口
 * ============================================================
 *
 * ⭐ 规约 specs/doccrm-alignment-refactor-spec.md §八 M04 / 决策 13、23:
 *   列表页 = <PageContainer> > <AppPageHeader> + <Panel> [<PageToolbar> <DataTable> <Pagination>]
 *   表单走 <FormDialog> + <FormGrid>，详情走 <DetailDrawer>（与 URL ?detail=<id> 同步）。
 *
 * ⚠️ 页面从这里 import，不要深路径引用单个文件 (重排文件时调用方不改)。
 */

export { default as PageContainer, Panel } from './PageContainer'
export type { PageContainerProps, PanelProps } from './PageContainer'
export { default as AppPageHeader } from './AppPageHeader'
export type { AppPageHeaderProps } from './AppPageHeader'
export { default as PageToolbar } from './PageToolbar'
export type { PageToolbarProps } from './PageToolbar'
export { default as SearchInput } from './SearchInput'
export type { SearchInputProps } from './SearchInput'
export { default as DataTable } from './DataTable'
export type { DataTableProps } from './DataTable'
export { default as StatusTag } from './StatusTag'
export type { StatusTagProps, StatusTone } from './StatusTag'
export { default as FormDialog } from './FormDialog'
export type { FormDialogProps } from './FormDialog'
export { default as DetailDrawer } from './DetailDrawer'
export type { DetailDrawerProps } from './DetailDrawer'
export { default as Pagination, PAGE_SIZE_OPTIONS } from './Pagination'
export type { PaginationProps } from './Pagination'
export { default as FormGrid, FormGridWide } from './FormGrid'
export type { FormGridProps } from './FormGrid'
export { resolveApprovalTone, resolveStatusTone } from './statusTone'
