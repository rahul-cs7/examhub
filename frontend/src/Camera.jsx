import React,{useEffect,useRef,useState} from 'react';
import {FaceDetector,FilesetResolver} from '@mediapipe/tasks-vision';
import {Camera as CameraIcon, ShieldCheck} from 'lucide-react';
import {api} from './api';
export default function Camera({attemptId,onReady}){
 const video=useRef(null),[status,setStatus]=useState('Starting camera…'),[error,setError]=useState('');
 const readyCallback=useRef(onReady); readyCallback.current=onReady;
 useEffect(()=>{
  let alive=true,stream,detector,interval,busy=false,lastWarning={},lastHeartbeat=0,previousTime=-1,failures=0,currentStatus='pending';
  const report=async(status,kind)=>{if(!alive)return;currentStatus=status;setStatus(status);if(attemptId){const t=Date.now(); if(kind&&t-(lastWarning[kind]||0)<10000)kind=undefined;if(kind)lastWarning[kind]=t;if(kind||t-lastHeartbeat>5000){lastHeartbeat=t;try{await api(`/attempts/${attemptId}/proctor`,'POST',{status,kind});}catch(e){if(alive)setError('Could not sync camera status. Check your connection.');}}}};
  (async()=>{try{
   stream=await navigator.mediaDevices.getUserMedia({video:{width:640,height:480},audio:false});
   if(!alive){stream.getTracks().forEach(t=>t.stop());return;}
   video.current.srcObject=stream;await video.current.play();
   const files=await FilesetResolver.forVisionTasks('https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.22-rc.20250304/wasm');
   detector=await FaceDetector.createFromOptions(files,{baseOptions:{modelAssetPath:'https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/latest/blaze_face_short_range.tflite'},runningMode:'VIDEO',minDetectionConfidence:0.5});
   if(!alive){detector.close();return;}
   readyCallback.current?.(true);setStatus('active');
   stream.getVideoTracks()[0].onended=()=>{readyCallback.current?.(false);report('disconnected','disconnected');};
   interval=setInterval(async()=>{if(busy||!alive)return;busy=true;try{if(stream.getVideoTracks()[0].readyState!=='live'||video.current.readyState<2){await report('disconnected','disconnected');readyCallback.current?.(false);return;}
    if(video.current.currentTime===previousTime){failures++;if(failures>=4){await report('disconnected','disconnected');readyCallback.current?.(false);}return;}previousTime=video.current.currentTime;failures=0;
    const count=detector.detectForVideo(video.current,performance.now()).detections.length;
    const state=count===0?'no_face':count>1?'multiple_faces':'active';readyCallback.current?.(state==='active');await report(state,state==='active'?undefined:state);
   }catch(e){readyCallback.current?.(false);await report('detector_error','detector_error');}finally{busy=false;}},1500);
  }catch(e){if(alive){setError('Camera or face detector unavailable. Allow camera access, check your connection, and retry.');readyCallback.current?.(false);report('disconnected','disconnected');}}})();
  const hidden=()=>{if(document.hidden)report(currentStatus==='pending'?'disconnected':currentStatus,'tab_hidden');};document.addEventListener('visibilitychange',hidden);
  return()=>{alive=false;clearInterval(interval);document.removeEventListener('visibilitychange',hidden);stream?.getTracks().forEach(t=>t.stop());detector?.close();readyCallback.current?.(false);};
 },[attemptId]);
 return <div className="camera-panel"><div className="section-line"><span><CameraIcon size={17}/> Live camera</span><span className={'badge '+(status==='active'?'green':'amber')}>{status==='active'?'Live':status.replaceAll('_',' ')}</span></div><div className="video-wrap"><video ref={video} autoPlay muted playsInline/><div className="face-frame"/></div><p className="muted small"><ShieldCheck size={14}/> Processed on your device. Video is never uploaded.</p>{error&&<p className="error">{error}</p>}</div>;
}
