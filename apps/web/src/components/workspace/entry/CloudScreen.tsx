"use client";
/** The gate of the Web service: what is behind it opens for the person who is signed in, and goes with them. */
import {SignedIn, useSignedIn} from "@/lib/web-account";
import CloudWorkspace from "./CloudWorkspace";
import {useDropped} from "./dropped";
import {Session, Waiting} from "./Parts";

export default function CloudScreen() {
  const {account, error, retry} = useSignedIn(), [dropped, take] = useDropped();
  if (account) return <SignedIn.Provider value={account}><Session><CloudWorkspace dropped={dropped} onFiles={take}/></Session></SignedIn.Provider>;
  return <Waiting text="接続を確認中…" error={error} held={dropped.files.length} problem={dropped.problem} onRetry={retry}/>;
}
