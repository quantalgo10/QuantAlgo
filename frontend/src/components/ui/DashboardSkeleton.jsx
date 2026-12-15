import React from 'react'
import { Skeleton } from '../ui/Skeleton'

const DashboardSkeleton = () => {
    return (
        <div className="flex h-screen overflow-hidden bg-dark-bg relative">
            {/* Sidebar Skeleton */}
            <div className="hidden md:flex w-72 h-full border-r border-dark-border flex-col p-4 gap-4">
                <div className="flex items-center justify-between mb-4">
                    <Skeleton className="h-6 w-32" />
                </div>

                {/* Contract Cards */}
                {[1, 2, 3].map((i) => (
                    <div key={i} className="p-4 border border-dark-border/30 rounded-xl space-y-3">
                        <div className="flex items-center gap-2">
                            <Skeleton className="h-8 w-8 rounded-lg" />
                            <Skeleton className="h-4 w-24" />
                        </div>
                        <div className="space-y-2">
                            <div className="flex justify-between"><Skeleton className="h-3 w-12" /><Skeleton className="h-3 w-20" /></div>
                            <div className="flex justify-between"><Skeleton className="h-3 w-12" /><Skeleton className="h-3 w-16" /></div>
                        </div>
                    </div>
                ))}
            </div>

            {/* Main Content Skeleton */}
            <div className="flex-1 flex flex-col overflow-hidden">
                {/* Header Strip */}
                <div className="border-b border-dark-border p-2">
                    <div className="flex items-center justify-between gap-4">
                        <div className="flex items-center gap-4">
                            <Skeleton className="h-8 w-20 rounded-lg" />
                            <div className="flex gap-4">
                                <Skeleton className="h-8 w-24" />
                                <Skeleton className="h-8 w-24" />
                            </div>
                        </div>

                        {/* Stats Strip */}
                        <div className="hidden md:flex items-center gap-6 px-6 py-1.5 bg-dark-surface/30 rounded-lg border border-dark-border/30">
                            <Skeleton className="h-8 w-24" />
                            <div className="w-px h-6 bg-dark-border/30"></div>
                            <Skeleton className="h-8 w-24" />
                            <div className="w-px h-6 bg-dark-border/30"></div>
                            <Skeleton className="h-8 w-24" />
                        </div>

                        <div className="flex gap-2">
                            <Skeleton className="h-8 w-8 rounded-lg" />
                            <Skeleton className="h-8 w-16 rounded-lg" />
                        </div>
                    </div>
                </div>

                {/* Tabs */}
                <div className="flex border-b border-dark-border">
                    <div className="flex-1 p-3"><Skeleton className="h-8 w-full max-w-[120px] mx-auto" /></div>
                    <div className="flex-1 p-3"><Skeleton className="h-8 w-full max-w-[120px] mx-auto" /></div>
                    <div className="flex-1 p-3"><Skeleton className="h-8 w-full max-w-[120px] mx-auto" /></div>
                </div>

                {/* Chart Area */}
                <div className="flex-1 p-4 relative">
                    <Skeleton className="w-full h-full rounded-xl" />
                </div>
            </div>
        </div>
    )
}

export default DashboardSkeleton
