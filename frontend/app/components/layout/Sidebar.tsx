"use client";

import React, { useState, useRef, useEffect, useSyncExternalStore } from "react";
import Link from "next/link";
import { Home, Activity, Users, BarChart3, ChevronDown, LogOut, Settings, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { useAuth } from "../../hooks/useAuth";

export type AppPage = 'dashboard' | 'simulation' | 'measures' | 'samples' | 'analysis' | 'account';

export interface SidebarUserData {
  user_email: string;
  user_id: string;
  pic_url: string;
}

interface SidebarProps {
  currentPage: AppPage;
  userData?: SidebarUserData | null;
}

const navItems = [
  { id: 'dashboard', href: '/dashboard', icon: Home, label: 'Dashboard' },
  { id: 'samples', href: '/samples', icon: Users, label: 'Samples' },
  { id: 'measures', href: '/measures', icon: BarChart3, label: 'Measures' },
  { id: 'simulation', href: '/simulation', icon: Activity, label: 'Simulation' },
] as const;

// Every page mounts its own sidebar, so the expanded/collapsed choice lives
// outside React state: in localStorage, read through useSyncExternalStore so
// the server render and hydration use the default and the stored choice
// applies right after, and client-side page changes mount it already correct.
const EXPANDED_KEY = "psycsim.sidebarExpanded";
const DEFAULT_EXPANDED = true;
const expandedListeners = new Set<() => void>();

function readExpanded(): boolean {
  try {
    const stored = window.localStorage.getItem(EXPANDED_KEY);
    return stored === null ? DEFAULT_EXPANDED : stored === "1";
  } catch {
    return DEFAULT_EXPANDED;
  }
}

function writeExpanded(expanded: boolean) {
  try {
    window.localStorage.setItem(EXPANDED_KEY, expanded ? "1" : "0");
  } catch {
    // Storage unavailable (private mode, blocked site data): the choice just won't persist.
  }
  expandedListeners.forEach((listener) => listener());
}

function subscribeExpanded(listener: () => void) {
  expandedListeners.add(listener);
  const onStorage = (event: StorageEvent) => {
    if (event.key === EXPANDED_KEY) listener();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    expandedListeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

function useSidebarExpanded(): [boolean, (expanded: boolean) => void] {
  const expanded = useSyncExternalStore(subscribeExpanded, readExpanded, () => DEFAULT_EXPANDED);
  return [expanded, writeExpanded];
}

export default function Sidebar({ currentPage, userData }: SidebarProps) {
  const [isExpanded, setIsExpanded] = useSidebarExpanded();
  const isCollapsed = !isExpanded;
  // Animate width only for a toggle the user made, not when a stored choice is restored.
  const [animate, setAnimate] = useState(false);
  const [profileDropdownOpen, setProfileDropdownOpen] = useState(false);
  const { signOut, isGuest } = useAuth();
  const dropdownRef = useRef<HTMLDivElement>(null);

  const toggleExpanded = () => {
    setAnimate(true);
    setIsExpanded(!isExpanded);
  };

  const handleSignOut = async () => {
    if (isGuest && !confirm("End your guest session? Everything you created will be erased.")) {
      return;
    }
    try {
      await signOut();
    } catch (error) {
      alert("Error signing out. Please try again.");
      console.error("Sign out error:", error);
    }
  };

  // Close dropdown when clicking outside
  useEffect(() => {
    if (!profileDropdownOpen) return;
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setProfileDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [profileDropdownOpen]);

  const transition = animate ? 'transition-all duration-300 ease-in-out' : '';

  return (
    <div
      className={`bg-gray-100 border-r border-gray-200 flex flex-col flex-shrink-0 relative ${transition} ${
        isCollapsed ? 'w-20' : 'w-64'
      }`}
    >
      {/* Logo + expand/collapse toggle */}
      <div className={`bg-gray-100 border-b border-gray-200 py-6 flex items-center overflow-hidden ${
        isCollapsed ? 'justify-center px-2' : 'justify-between pl-8 pr-4'
      }`}>
        {isCollapsed ? (
          <button
            type="button"
            onClick={toggleExpanded}
            aria-label="Expand sidebar"
            title="Expand sidebar"
            className="group w-10 h-10 rounded-lg flex items-center justify-center hover:bg-gray-200 transition-colors"
          >
            <span className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center group-hover:hidden group-focus-visible:hidden">
              <span className="text-white font-bold text-sm">P</span>
            </span>
            <PanelLeftOpen className="w-5 h-5 text-gray-600 hidden group-hover:block group-focus-visible:block" />
          </button>
        ) : (
          <>
            <h1 className="text-2xl font-bold text-blue-600 whitespace-nowrap">Psycsim</h1>
            <button
              type="button"
              onClick={toggleExpanded}
              aria-label="Collapse sidebar"
              title="Collapse sidebar"
              className="p-2 rounded-lg text-gray-500 hover:text-gray-700 hover:bg-gray-200 transition-colors"
            >
              <PanelLeftClose className="w-5 h-5" />
            </button>
          </>
        )}
      </div>

      {/* Navigation */}
      <nav className={`flex-1 pt-4 overflow-hidden ${isCollapsed ? 'px-2' : 'px-4'}`}>
        <div className="space-y-2">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = currentPage === item.id;

            return (
              <Link
                key={item.id}
                href={item.href}
                title={isCollapsed ? item.label : undefined}
                aria-label={item.label}
                className={`flex items-center rounded-lg transition-colors duration-200 py-3 ${
                  isCollapsed ? 'justify-center px-3' : 'gap-3 px-4'
                } ${
                  isActive
                    ? 'text-white bg-blue-600'
                    : 'text-gray-700 hover:bg-gray-200'
                }`}
              >
                <Icon className="w-5 h-5 flex-shrink-0" />
                {!isCollapsed && (
                  <span className={`${isActive ? 'font-medium' : ''} whitespace-nowrap`}>
                    {item.label}
                  </span>
                )}
              </Link>
            );
          })}
        </div>
      </nav>

      {/* Account Section */}
      {userData && (
        <div className={`border-t border-gray-300 ${isCollapsed ? 'p-2' : 'p-4'}`}>
          <div className="relative" ref={dropdownRef}>
            <button
              onClick={(e) => {
                e.stopPropagation();
                setProfileDropdownOpen(!profileDropdownOpen);
              }}
              title={isCollapsed ? (isGuest ? 'Guest' : userData.user_email) : undefined}
              className={`flex items-center w-full gap-3 px-3 py-2 overflow-hidden text-sm font-medium text-gray-700 hover:bg-gray-200 rounded-lg transition-colors ${
                isCollapsed ? 'justify-center' : ''
              }`}
            >
              {/* Profile Picture */}
              <div className="w-8 h-8 rounded-full bg-gradient-to-r from-blue-500 to-purple-600 flex items-center justify-center text-white text-sm font-semibold flex-shrink-0">
                {userData.pic_url ? (
                  <img
                    src={userData.pic_url}
                    alt="Profile"
                    className="w-8 h-8 rounded-full object-cover"
                  />
                ) : (
                  <span>
                    {isGuest ? 'G' : (userData.user_email?.split('@')[0]?.charAt(0) || 'U').toUpperCase()}
                  </span>
                )}
              </div>

              {!isCollapsed && (
                <>
                  <div className="flex-1 text-left min-w-0">
                    <div className="font-medium text-gray-900 truncate">
                      {isGuest ? 'Guest' : userData.user_email?.split('@')[0] || 'User'}
                    </div>
                    <div className="text-xs text-gray-500 truncate">
                      {isGuest ? 'Not saved to an account' : userData.user_email || 'Loading...'}
                    </div>
                  </div>

                  <ChevronDown className={`w-4 h-4 flex-shrink-0 transition-transform ${profileDropdownOpen ? 'rotate-180' : ''}`} />
                </>
              )}
            </button>

            {profileDropdownOpen && (
              <div className="absolute bottom-full left-0 mb-2 w-56 bg-white border border-gray-200 rounded-lg shadow-lg z-50">
                <div className="py-1">
                  {isGuest ? (
                    <Link
                      href="/?signup=1"
                      onClick={() => setProfileDropdownOpen(false)}
                      className="flex items-center gap-3 w-full px-4 py-2 text-sm text-gray-700 hover:bg-gray-100"
                    >
                      <Settings className="w-4 h-4" />
                      Sign up to save your work
                    </Link>
                  ) : (
                    <Link
                      href="/account"
                      onClick={() => setProfileDropdownOpen(false)}
                      className="flex items-center gap-3 w-full px-4 py-2 text-sm text-gray-700 hover:bg-gray-100"
                    >
                      <Settings className="w-4 h-4" />
                      Account Settings
                    </Link>
                  )}
                  <div className="my-1 border-t border-gray-100" />
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      handleSignOut();
                    }}
                    className="flex items-center gap-3 w-full px-4 py-2 text-sm text-red-600 hover:bg-red-50"
                  >
                    <LogOut className="w-4 h-4" />
                    {isGuest ? 'End guest session' : 'Sign out'}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Footer */}
      {!isCollapsed && (
        <div className="border-t border-gray-300 p-4 overflow-hidden">
          <div className="text-sm text-gray-600 whitespace-nowrap">
            © {new Date().getFullYear()} Psycsim
          </div>
        </div>
      )}
    </div>
  );
}
