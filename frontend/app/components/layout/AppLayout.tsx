"use client";

import React from "react";
import Sidebar, { type AppPage, type SidebarUserData } from "./Sidebar";
import GuestModeLayer from "../GuestMode";

interface AppLayoutProps {
  currentPage: AppPage;
  userData?: SidebarUserData | null;
  children: React.ReactNode;
}

export default function AppLayout({ currentPage, userData, children }: AppLayoutProps) {
  return (
    <div className="flex h-screen bg-gray-50">
      <Sidebar currentPage={currentPage} userData={userData} />
      <div className="flex-1 flex flex-col min-w-0">
        <GuestModeLayer />
        {children}
      </div>
    </div>
  );
}
