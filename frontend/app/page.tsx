"use client"
// Landing page: sign-in options for visitors, shortcuts into the app for signed-in users.

import { useEffect } from "react"
import { useRouter } from 'next/navigation'
import Link from "next/link"
import { Button } from "@/components/ui/button";
import OneTapComponent from "./components/onetap"
import EmailOtpLogin from "./components/EmailOtpLogin"
import { db } from "./utils/db";
import { useAuth } from "./hooks/useAuth"
import { startGuestSession } from "./utils/guest"

export default function Home() {
  const router = useRouter()
  const { user, isAuthenticated, isGuest } = useAuth()
  const hasAccount = isAuthenticated && !isGuest

  // Try the app without an account: data stays in this tab only.
  const handleTryAsGuest = () => {
    startGuestSession()
    router.push("/dashboard")
  }

  // Push user data to user_emails table when user is authenticated
  useEffect(() => {
    const pushUserToDatabase = async () => {
      if (user && hasAccount) {
        try {
          const { error: insertError } = await db
            .from('user_emails')
            .upsert({
              uuid: crypto.randomUUID(),
              user_email: user.user_email,
              user_id: user.user_id,
              pic_url: user.pic_url
            }, {
              onConflict: 'user_email'
            })
          
          if (insertError) {
            console.error('Error inserting user data:', insertError)
          }
        } catch (insertError) {
          console.error('Error pushing user data to database:', insertError)
        }
      }
    }
    
    pushUserToDatabase()
  }, [user, hasAccount])

  // Return the home page.
  return (
      <div className="max-w-6xl mx-auto p-6 space-y-8">
        <main className="space-y-8">
          {/* Authentication banner */}
          <section className="max-w-7xl mx-auto px-6 py-16 grid grid-cols-1 md:grid-cols-2 gap-8 items-center">
            <div>
              <h1 className="text-4xl md:text-5xl font-bold text-[#8302AE] mb-6">Welcome to Psycsim Portal!</h1>
              <p className="text-gray-700 mb-8 max-w-lg">
                Your gateway to cutting-edge cognitive simulations powered by artificial intelligence. Experience the future
                of social scientific experimentation today.
              </p>
              {hasAccount && user ? (
                <div className="flex gap-3">
                  <Link href="/dashboard">
                    <button
                      className="bg-gradient-to-r from-[#8302AE] to-[#6a4bc4] text-white font-bold py-3 px-6 rounded-lg shadow-md hover:from-[#6a4bc4] hover:to-[#8302AE] transition-all"
                    >
                      Go to Dashboard
                    </button>
                  </Link>
                  <Link href="/simulation?new=true">
                    <Button
                      variant="outline"
                      className="border-[#8302AE] text-[#8302AE] font-bold py-3 px-6 rounded-lg hover:bg-[#8302AE] hover:text-white transition-all"
                    >
                      Start New Simulation
                    </Button>
                  </Link>
                </div>
              ) : (
                <div className="text-gray-500 flex flex-col items-start gap-4">
                  <OneTapComponent />
                  <div className="flex w-[250px] items-center gap-3 text-xs text-gray-400">
                    <div className="h-px flex-1 bg-gray-200" />
                    or
                    <div className="h-px flex-1 bg-gray-200" />
                  </div>
                  <EmailOtpLogin />
                  <div className="flex w-[250px] items-center gap-3 text-xs text-gray-400">
                    <div className="h-px flex-1 bg-gray-200" />
                    or
                    <div className="h-px flex-1 bg-gray-200" />
                  </div>
                  <div className="w-[250px]">
                    <Button
                      type="button"
                      variant="outline"
                      onClick={handleTryAsGuest}
                      className="w-full border-[#8302AE] text-[#8302AE] hover:bg-[#8302AE] hover:text-white"
                    >
                      Continue as guest
                    </Button>
                    <p className="mt-2 text-xs text-gray-500 leading-snug">
                      {isGuest
                        ? "Sign in above to save the work from your guest session to an account."
                        : "No account needed. Your work stays in this browser tab and is erased when you close it."}
                    </p>
                  </div>
                </div>
              )}
            </div>
            <div className="flex justify-center">
              <img
                src="https://imgproxy.gamma.app/resize/quality:80/resizing_type:fit/width:1200/https://cdn.gamma.app/wbxlv1atbikacw4/generated-images/JRfwHX2FKaUmHiSNNnGGT.png"
                alt="Neural network visualization"
                className="rounded-lg shadow-lg"
              />
            </div>
          </section>
        </main>
      </div>
  );
}
