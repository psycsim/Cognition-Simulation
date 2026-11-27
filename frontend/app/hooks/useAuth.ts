import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { supabase } from '../utils/supabase';
import { GUEST_EVENT, endGuestSession, getGuestSession, leaveGuestMode } from '../utils/guest';

interface UserData {
  user_email: string;
  user_id: string;
  pic_url: string;
  name?: string;
}

interface UseAuthReturn {
  user: UserData | null;
  isLoading: boolean;
  /** True for signed-in users and for guests (pages are usable by both). */
  isAuthenticated: boolean;
  /** True in guest mode: no account, data lives only in this tab. */
  isGuest: boolean;
  signOut: () => Promise<void>;
}

/** Stand-in user for guest mode; user_id is the per-tab guest id. */
function guestUser(): UserData | null {
  const session = getGuestSession();
  if (!session) return null;
  return { user_email: '', user_id: session.guestId, pic_url: '', name: 'Guest' };
}

export function useAuth(): UseAuthReturn {
  const [user, setUser] = useState<UserData | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [isGuest, setIsGuest] = useState(false);
  const router = useRouter();

  const signOut = async () => {
    // Guests "sign out" by ending the guest session, which erases their work.
    if (getGuestSession()) {
      endGuestSession();
      setUser(null);
      setIsAuthenticated(false);
      setIsGuest(false);
      router.push('/');
      return;
    }
    try {
      const { error } = await supabase.auth.signOut();
      if (error) {
        console.error('Error signing out:', error);
      } else {
        setUser(null);
        setIsAuthenticated(false);
        localStorage.removeItem("supabaseUser");
        router.push('/');
      }
    } catch (error) {
      console.error('Error signing out:', error);
      // Fallback to manual cleanup
      setUser(null);
      setIsAuthenticated(false);
      localStorage.removeItem("supabaseUser");
      window.location.replace('/');
    }
  };

  useEffect(() => {
    let isMounted = true;
    
    const initializeAuth = async () => {
      
      try {
        // First, try to get user from localStorage immediately
        const storedUser = localStorage.getItem("supabaseUser");
        if (storedUser) {
          try {
            const parsedUser = JSON.parse(storedUser);
            
            const userData: UserData = {
              user_email: parsedUser.email || '',
              user_id: parsedUser.id,
              pic_url: parsedUser.identities?.[0]?.identity_data?.avatar_url || parsedUser.identities?.[0]?.identity_data?.picture || '',
              name: parsedUser.identities?.[0]?.identity_data?.full_name || parsedUser.identities?.[0]?.identity_data?.name || parsedUser.email || ''
            };
            
            if (isMounted) {
              setUser(userData);
              setIsAuthenticated(true);
              setIsLoading(false);
            }
          } catch (e) {
            console.error("Error parsing localStorage user:", e);
          }
        }
        const { data: { session }, error: sessionError } = await supabase.auth.getSession();
        
        if (sessionError) {
          console.error("Error getting session:", sessionError);
          if (isMounted) {
            setIsLoading(false);
          }
          return;
        }

        if (session?.user) {
          // A real account always wins over guest mode.
          leaveGuestMode();
          const userData: UserData = {
            user_email: session.user.email || '',
            user_id: session.user.id,
            pic_url: session.user.identities?.[0]?.identity_data?.avatar_url || session.user.identities?.[0]?.identity_data?.picture || '',
            name: session.user.identities?.[0]?.identity_data?.full_name || session.user.identities?.[0]?.identity_data?.name || session.user.email || ''
          };
          
          if (isMounted) {
            setUser(userData);
            setIsAuthenticated(true);
            setIsGuest(false);
            setIsLoading(false);
          }
        } else {
          const guest = guestUser();
          if (guest && isMounted) {
            setUser(guest);
            setIsAuthenticated(true);
            setIsGuest(true);
            setIsLoading(false);
          } else if (!storedUser && isMounted) {
            setIsLoading(false);
          }
        }
      } catch (error) {
        console.error("Authentication initialization failed:", error);
        if (isMounted) {
          setIsLoading(false);
        }
      }
    };

    // Listen for auth state changes
    const { data: { subscription } } = supabase.auth.onAuthStateChange(
      async (event, session) => {
        if (!isMounted) return;
        
        if ((event === 'SIGNED_IN' || event === 'TOKEN_REFRESHED' || event === 'INITIAL_SESSION') && session?.user) {
          const userData: UserData = {
            user_email: session.user.email || '',
            user_id: session.user.id,
            pic_url: session.user.identities?.[0]?.identity_data?.avatar_url || session.user.identities?.[0]?.identity_data?.picture || '',
            name: session.user.identities?.[0]?.identity_data?.full_name || session.user.identities?.[0]?.identity_data?.name || session.user.email || ''
          };
          leaveGuestMode();
          setUser(userData);
          setIsAuthenticated(true);
          setIsGuest(false);
          setIsLoading(false);
        } else if (event === 'SIGNED_OUT') {
          setUser(null);
          setIsAuthenticated(false);
          setIsGuest(false);
          setIsLoading(false);
          router.push('/');
        }
      }
    );

    // Guest mode started/ended in this tab (e.g. "Continue as guest", "End guest session").
    const onGuestChange = async () => {
      if (!isMounted) return;
      const guest = guestUser();
      if (guest) {
        // Keep the same object when nothing changed so pages' [user] effects don't re-run
        // (this event also fires on every guest data write).
        setUser((prev) => (prev && prev.user_id === guest.user_id ? prev : guest));
        setIsAuthenticated(true);
        setIsGuest(true);
        setIsLoading(false);
        return;
      }
      setIsGuest((wasGuest) => {
        if (wasGuest) {
          // Guest mode ended without a sign-in: fall back to the real session, if any.
          supabase.auth.getSession().then(({ data: { session } }) => {
            if (!isMounted || session?.user) return;
            setUser(null);
            setIsAuthenticated(false);
          });
        }
        return false;
      });
    };
    window.addEventListener(GUEST_EVENT, onGuestChange);

    // Initialize auth
    initializeAuth();

    // Cleanup function
    return () => {
      isMounted = false;
      subscription.unsubscribe();
      window.removeEventListener(GUEST_EVENT, onGuestChange);
    };
  }, [router]);

  return {
    user,
    isLoading,
    isAuthenticated,
    isGuest,
    signOut
  };
} 